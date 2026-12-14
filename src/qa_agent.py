"""T7: QA Agent — 생성 코드의 업무 커버리지와 안전성을 검증한다.

static_check(문법/금지패턴)에 더해 다음을 확인한다.
- 필수 파일 존재
- 진입점 안전 게이트(--dry-run / --approve / logging)
- 명세 단계가 생성 코드에 반영되었는지(단계 커버리지)
- 출력 경로/파일 처리 존재
- 샌드박스 실행 결과(선택)
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .models import AutomationSpec, GeneratedCode

REQUIRED_FILES = ("main.py", "config.yaml", "requirements.txt", "README.md")
SAFE_TOKENS = ("--dry-run", "--approve", "logging")
FORBIDDEN = ("os.system", "shutil.rmtree", "eval(", "shell=True")


@dataclass
class QAIssue:
    severity: str  # P0 | P1 | P2
    check: str
    message: str

    def to_dict(self) -> Dict[str, Any]:
        return {"severity": self.severity, "check": self.check, "message": self.message}


@dataclass
class QAReport:
    passed: bool = True
    step_coverage: float = 0.0
    issues: List[QAIssue] = field(default_factory=list)
    checks: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "step_coverage": round(self.step_coverage, 3),
            "issues": [i.to_dict() for i in self.issues],
            "checks": list(self.checks),
        }

    def repair_text(self) -> str:
        """재생성 프롬프트에 되먹일 오류 문자열."""
        return "\n".join(
            f"[{i.severity}/{i.check}] {i.message}" for i in self.issues
        )


class QAAgent:
    """생성 코드를 명세 기준으로 검증하는 QA 에이전트."""

    def review(
        self,
        generated: GeneratedCode,
        spec: AutomationSpec,
        sandbox_result: Optional[Dict[str, Any]] = None,
    ) -> QAReport:
        """검증을 수행하고 QAReport를 반환한다."""
        report = QAReport()
        files = generated.files or {}
        combined = "\n".join(str(v) for k, v in files.items() if k.endswith(".py"))
        lowered = combined.lower()

        for name in REQUIRED_FILES:
            ok = name in files and bool(files[name].strip())
            report.checks.append({"check": f"file/{name}", "passed": ok})
            if not ok:
                report.issues.append(QAIssue("P0", "file", f"필수 파일 누락: {name}"))

        main_code = files.get("main.py", "")
        for token in SAFE_TOKENS:
            ok = token in main_code
            report.checks.append({"check": f"safety/{token}", "passed": ok})
            if not ok:
                report.issues.append(QAIssue("P0", "safety", f"안전 요소 누락: {token}"))

        for token in FORBIDDEN:
            if token.lower() in lowered:
                report.issues.append(QAIssue("P0", "forbidden", f"금지 패턴 사용: {token}"))

        coverage, missing = self._step_coverage(spec, lowered)
        report.step_coverage = coverage
        report.checks.append(
            {"check": "step_coverage", "passed": coverage >= 0.6, "value": round(coverage, 3)}
        )
        if coverage < 0.6:
            report.issues.append(
                QAIssue("P1", "coverage", f"단계 커버리지 {coverage:.0%} < 60%: {missing[:5]}")
            )

        output_path = str(getattr(spec, "output_path", "") or "")
        has_output = bool(output_path) and output_path.lower() in lowered
        if output_path:
            report.checks.append({"check": "output_path", "passed": has_output})
            if not has_output:
                report.issues.append(
                    QAIssue("P1", "output", f"출력 경로 {output_path}가 코드에 반영되지 않음")
                )

        if sandbox_result is not None:
            status = str(sandbox_result.get("status", ""))
            ok = status == "pass"
            report.checks.append({"check": "sandbox", "passed": ok, "status": status})
            if not ok:
                report.issues.append(
                    QAIssue("P0", "sandbox", f"샌드박스 결과: {status} - {sandbox_result.get('stderr', '')[:300]}")
                )

        report.passed = not any(i.severity == "P0" for i in report.issues)
        return report

    @staticmethod
    def _step_coverage(spec: AutomationSpec, code_lower: str) -> Tuple[float, List[str]]:
        """명세의 각 단계가 코드에 반영되었는지 확인한다."""
        steps = list(getattr(spec, "steps", []) or [])
        if not steps:
            return 1.0, []
        missing: List[str] = []
        matched = 0
        for step in steps:
            action = str(getattr(step, "action", "") or "")
            keywords = QAAgent._keywords(action)
            if any(k.lower() in code_lower for k in keywords):
                matched += 1
            else:
                missing.append(action)
        return matched / len(steps), missing

    @staticmethod
    def _keywords(action: str) -> List[str]:
        """액션 라벨에서 코드 매칭용 키워드를 뽑는다."""
        mapping = {
            "click": ["click", "mouse", "pyautogui"],
            "press key": ["press", "key", "hotkey", "write"],
            "clipboard": ["clipboard", "copy", "paste", "openpyxl", "read"],
            "save": ["save", "write", "to_excel", "output"],
            "open": ["open", "load_workbook", "launch"],
            "search": ["search", "find", "locate"],
            "login": ["login", "auth", "signin"],
        }
        lowered = action.lower()
        found: List[str] = []
        for key, values in mapping.items():
            if key in lowered:
                found.extend(values)
        return found or [action]
