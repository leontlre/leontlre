"""WORKFLOW VISION AI MVP 파이프라인의 코드 생성 모듈 (T1 강화).

개선 사항:
- LLM 응답을 JSON 객체 / JSON 펜스 / 다양한 파일 헤더 형태로 파싱
- 정적 검사 실패 시 오류를 프롬프트에 되먹여 최대 N회 재생성
- 생성 근거(시도 횟수, 소스, 파싱 파일)를 GeneratedCode.metadata에 기록
"""

import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .llm_client import LLMClient, StubLLMClient  # 재수출(하위 호환)

from .models import AutomationSpec, GeneratedCode, PromptBundle, TestReport
from .static_check import static_check

__all__ = ["LLMClient", "StubLLMClient", "CodeGenerator"]

STUB_MAIN_PY = (
    '"""WORKFLOW VISION AI 자동화 코드 초안 (Stub LLM 생성 결과)."""\n'
    "\n"
    "import argparse\n"
    "import logging\n"
    "import time\n"
    "\n"
    "logging.basicConfig(level=logging.INFO)\n"
    "logger = logging.getLogger(__name__)\n"
    "\n"
    "\n"
    "def run_workflow(input_path: str, output_path: str) -> None:\n"
    '    logger.info("workflow_start input=%s output=%s", input_path, output_path)\n'
    "    time.sleep(0)\n"
    "\n"
    "\n"
    "def main() -> int:\n"
    '    parser = argparse.ArgumentParser(description="WORKFLOW VISION AI automation draft")\n'
    '    parser.add_argument("--dry-run", action="store_true", help="dry-run: 실행 전 검증")\n'
    '    parser.add_argument("--approve", action="store_true", help="approve: 사용자 승인 후 실행")\n'
    '    parser.add_argument("--timeout", type=int, default=30, help="timeout(초)")\n'
    "    args = parser.parse_args()\n"
    "    if not args.approve and not args.dry_run:\n"
    '        parser.error("dry-run 또는 approve 모드로 실행해야 합니다.")\n'
    '    logger.info("automation_executed dry_run=%s approve=%s", args.dry_run, args.approve)\n'
    "    return 0\n"
    "\n"
    "\n"
    'if __name__ == "__main__":\n'
    "    raise SystemExit(main())\n"
)

STUB_STEPS_PY = (
    '"""WORKFLOW VISION AI 자동화 단계 정의 (Stub)."""\n'
    "\n"
    "from typing import Dict, List\n"
    "\n"
    "\n"
    "def get_steps() -> List[Dict]:\n"
    '    return [\n'
    '        {"step_id": "step_1", "action": "Click left"},\n'
    "    ]\n"
)

STUB_CONFIG_YAML = (
    "{\n"
    '  "dry_run": true,\n'
    '  "approve": false,\n'
    '  "timeout": 30\n'
    "}\n"
)

STUB_REQUIREMENTS_TXT = "opencv-python\npyautogui\n"

STUB_README_MD = (
    "# WORKFLOW VISION AI 자동화 초안\n"
    "\n"
    "- 안전 게이트: --dry-run, --approve\n"
    "- 로깅 및 타임아웃 포함\n"
)

DEFAULT_FILES: Dict[str, str] = {
    "main.py": STUB_MAIN_PY,
    "steps.py": STUB_STEPS_PY,
    "config.yaml": STUB_CONFIG_YAML,
    "requirements.txt": STUB_REQUIREMENTS_TXT,
    "README.md": STUB_README_MD,
}
ALLOWED_FILES = set(DEFAULT_FILES) | {"steps/*.py"}

_FENCE_RE = re.compile(r"```([A-Za-z0-9_+-]*)[^\n]*\n(.*?)```", re.DOTALL)
_FILENAME_RE = re.compile(
    r"(?m)^\s*(?:#{1,4}\s*|[*_\-]{1,3}\s*|file\s*[:=]\s*|//\s*)?"
    r"[`\"']?((?:[\w.-]+/)*[\w.-]+\.(?:py|ya?ml|txt|md))[`\"']?\s*$",
    re.IGNORECASE,
)
_INFO_NAME_RE = re.compile(r"(?:file\s*[:=]|title\s*=|[:\s])\s*([\w.-]+\.(?:py|ya?ml|txt|md))", re.I)


class CodeGenerator:
    """프롬프트 번들과 명세로 자동화 코드를 생성한다."""

    def __init__(self, llm_client: Optional[LLMClient] = None) -> None:
        self.llm_client = llm_client if llm_client is not None else StubLLMClient()

    def generate(
        self,
        prompt_bundle: PromptBundle,
        spec: AutomationSpec,
        previous_error: str = "",
        attempt: int = 1,
        prefer_json: bool = False,
    ) -> GeneratedCode:
        """LLM 응답(또는 스텁)으로 코드 파일 dict를 생성한다.

        Args:
            prompt_bundle: 프롬프트 번들.
            spec: 자동화 명세.
            previous_error: 재생성 시 전달할 정적 검사 오류.
            attempt: 현재 시도 번호.
            prefer_json: JSON 모드 응답을 요청할지 여부.

        Returns:
            GeneratedCode (files + metadata).
        """
        system_prompt = getattr(prompt_bundle, "system_prompt", "") or ""
        user_prompt = prompt_bundle.user_prompt
        if previous_error:
            system_prompt += (
                "\n[재생성 지시] 이전 생성 코드가 정적 검사에 실패했습니다. "
                "아래 오류를 모두 수정한 전체 파일을 다시 출력하세요.\n"
            )
            user_prompt += (
                "\n\n--- 이전 오류 ---\n" + previous_error[:4000] + "\n--- 오류 끝 ---\n"
                "수정된 모든 파일을 파일명과 코드 블록으로 다시 출력하세요."
            )

        response, source = "", "stub"
        try:
            chat = getattr(self.llm_client, "chat", None)
            if callable(chat):
                messages = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ]
                if prefer_json and hasattr(self.llm_client, "chat_json"):
                    parsed_json = self.llm_client.chat_json(messages)
                    response = json.dumps(parsed_json, ensure_ascii=False)
                else:
                    response = chat(messages)
            else:
                response = self.llm_client.generate(user_prompt)
            if response:
                source = "llm"
        except Exception:
            response, source = "", "stub"

        parsed = self._parse_files(response)
        files = dict(DEFAULT_FILES)
        files.update(parsed)
        return GeneratedCode(
            files=files,
            metadata={
                "attempt": int(attempt),
                "source": source,
                "parsed_files": sorted(parsed),
                "spec_id": getattr(spec, "spec_id", ""),
            },
        )

    def generate_until_valid(
        self,
        prompt_bundle: PromptBundle,
        spec: AutomationSpec,
        max_attempts: int = 3,
        prefer_json: bool = False,
        qa_agent: Optional[Any] = None,
    ) -> Tuple[GeneratedCode, TestReport, int]:
        """정적 검사를 통과할 때까지 재생성한다.

        Args:
            prompt_bundle: 프롬프트 번들.
            spec: 자동화 명세.
            max_attempts: 최대 생성 횟수(1 이상).
            prefer_json: JSON 모드 사용 여부.
            qa_agent: 주입 시 정적 검사 후 QA 검증도 수행하고 오류를 되먹인다.

        Returns:
            (최종 GeneratedCode, 최종 TestReport, 실제 시도 횟수)
        """
        max_count = max(1, int(max_attempts))
        used_attempts = 0
        previous_error = ""
        generated: Optional[GeneratedCode] = None
        report: Optional[TestReport] = None
        qa_report: Optional[Any] = None

        for attempt in range(1, max_count + 1):
            used_attempts = attempt
            generated = self.generate(
                prompt_bundle,
                spec,
                previous_error=previous_error,
                attempt=attempt,
                prefer_json=prefer_json,
            )
            report = static_check(generated)
            qa_report = None
            if qa_agent is not None:
                qa_report = qa_agent.review(generated, spec)
            if report.passed and (qa_report is None or qa_report.passed):
                break
            parts: List[str] = []
            if report.errors:
                parts.extend(report.errors)
            if qa_report is not None and not qa_report.passed:
                parts.append(qa_report.repair_text())
            previous_error = "\n".join(parts) if parts else "원인 불명의 검사 실패"

        assert generated is not None and report is not None
        generated.metadata["total_attempts"] = used_attempts
        generated.metadata["final_passed"] = bool(report.passed)
        generated.metadata["remaining_errors"] = list(report.errors)
        generated.metadata["qa_passed"] = bool(qa_report.passed) if qa_report is not None else None
        generated.metadata["qa_issues"] = (
            [i.to_dict() for i in qa_report.issues] if qa_report is not None else []
        )
        generated.metadata["step_coverage"] = (
            qa_report.step_coverage if qa_report is not None else None
        )
        return generated, report, used_attempts

    def _parse_files(self, response: str) -> Dict[str, str]:
        """LLM 응답에서 파일명→내용 매핑을 추출한다."""
        text = (response or "").strip()
        if not text:
            return {}

        # 1) JSON 객체: {"main.py": "..."} 또는 {"files": {...}}
        parsed = self._parse_json_object(text)
        if parsed:
            return parsed

        # 2) 파일명 헤더/펜스 info + 코드 블록
        result: Dict[str, str] = {}
        for match in _FENCE_RE.finditer(text):
            info, code = match.group(1) or "", match.group(2).strip("\n")
            name = self._name_from_info(info)
            if not name:
                prefix = text[max(0, match.start() - 300) : match.start()]
                candidates = list(_FILENAME_RE.finditer(prefix))
                if candidates:
                    name = self._safe_name(candidates[-1].group(1))
            if not name:
                # 이름 없는 python 블록은 순서대로 main.py, steps.py에 매핑
                if info.lower() in ("python", "py") and not result:
                    name = "main.py"
                elif info.lower() in ("python", "py") and "main.py" in result and "steps.py" not in result:
                    name = "steps.py"
                else:
                    continue
            result[name] = code + "\n"
        return result

    @staticmethod
    def _parse_json_object(text: str) -> Dict[str, str]:
        """JSON 객체 또는 ```json 펜스 안의 객체를 파싱한다."""
        candidates: List[str] = [text]
        if "```" in text:
            for match in _FENCE_RE.finditer(text):
                if (match.group(1) or "").lower() in ("json", ""):
                    candidates.append(match.group(2).strip())
        for candidate in candidates:
            if not candidate.startswith("{"):
                continue
            try:
                obj = json.loads(candidate)
            except (ValueError, TypeError):
                continue
            if isinstance(obj, dict) and "files" in obj and isinstance(obj["files"], dict):
                obj = obj["files"]
            if isinstance(obj, dict):
                result = {
                    CodeGenerator._safe_name(k): str(v)
                    for k, v in obj.items()
                    if isinstance(v, str) and CodeGenerator._safe_name(k)
                }
                if result:
                    return result
        return {}

    @staticmethod
    def _name_from_info(info: str) -> str:
        """코드블록 정보 문자열에서 파일명을 추출한다."""
        if not info:
            return ""
        lower = info.lower()
        if lower in ("python", "py", "yaml", "yml", "text", "txt", "md", "json"):
            return ""
        match = _INFO_NAME_RE.search(info)
        return CodeGenerator._safe_name(match.group(1)) if match else ""

    @staticmethod
    def _safe_name(raw: str) -> str:
        """경로 탐색을 막고 허용된 파일명만 통과시킨다."""
        name = str(raw).strip().replace("\\", "/")
        name = name.split("/")[-1].lstrip("./")
        if name in ALLOWED_FILES or re.fullmatch(r"[\w.-]+\.(?:py|ya?ml|txt|md)", name):
            return name
        return ""
