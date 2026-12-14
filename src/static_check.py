"""WORKFLOW VISION AI MVP 파이프라인의 정적 검사 모듈."""

from typing import List

from .models import GeneratedCode, TestReport

SECRET_KEYWORDS: tuple = (
    "password",
    "passwd",
    "secret",
    "api_key",
    "token",
    "pwd",
)


def _has_hardcoded_secret(content: str) -> bool:
    """비밀번호/시크릿 등이 문자열 리터럴에 하드코딩되어 있는지 검사한다."""
    lowered = content.lower()
    for kw in SECRET_KEYWORDS:
        start = 0
        while True:
            idx = lowered.find(kw, start)
            if idx == -1:
                break
            j = idx + len(kw)
            while j < len(lowered) and (lowered[j].isalnum() or lowered[j] == "_"):
                j += 1
            if (
                j < len(lowered)
                and lowered[j] == "="
                and j + 1 < len(lowered)
                and lowered[j + 1] in ("'", '"')
            ):
                return True
            start = idx + 1
    return False


def _has_shell_true(content: str) -> bool:
    """subprocess 호출에 shell=True 가 포함되어 있는지 검사한다."""
    lowered = content.lower()
    return "subprocess" in lowered and (
        "shell=true" in lowered or "shell = true" in lowered
    )


def static_check(code: GeneratedCode) -> TestReport:
    """생성된 코드에 대해 정적 검사를 수행한다.

    - Python 파일 compile 검사
    - 금지 패턴 스캔 (os.system, subprocess shell=True, eval, shutil.rmtree, 하드코딩 시크릿)
    - 필수 안전 요소 검사 (--dry-run, --approve, logging)

    Args:
        code: 검사 대상 GeneratedCode.

    Returns:
        TestReport (passed, checks, errors).
    """
    checks: List[dict] = []
    errors: List[str] = []

    files = code.files or {}
    for name in sorted(files):
        content = files[name] or ""
        if not name.endswith(".py"):
            continue

        try:
            compile(content, name, "exec")
            checks.append({"check": f"compile/{name}", "passed": True, "message": "OK"})
        except Exception as exc:
            checks.append(
                {"check": f"compile/{name}", "passed": False, "message": f"컴파일 실패: {exc}"}
            )
            errors.append(f"{name}: 컴파일 실패 - {exc}")

        forbidden_hits = []
        if "os.system" in content:
            forbidden_hits.append("os.system 사용 금지")
        if "shutil.rmtree" in content:
            forbidden_hits.append("shutil.rmtree 사용 금지")
        if "eval(" in content:
            forbidden_hits.append("eval 사용 금지")
        if _has_shell_true(content):
            forbidden_hits.append("subprocess shell=True 사용 금지")
        if _has_hardcoded_secret(content):
            forbidden_hits.append("하드코딩된 비밀 키 사용 금지")
        for msg in forbidden_hits:
            checks.append({"check": f"forbidden/{name}", "passed": False, "message": msg})
            errors.append(f"{name}: {msg}")

        # 안전 게이트는 진입점(main.py)에만 요구한다. 단계 모듈은 순수 함수여도 된다.
        if name == "main.py":
            required_items = [
                ("--dry-run", "--dry-run 게이트"),
                ("--approve", "--approve 게이트"),
                ("logging", "로깅"),
            ]
            for flag, label in required_items:
                ok = flag in content
                checks.append(
                    {"check": f"required/{name}/{label}", "passed": ok, "message": "OK" if ok else f"필수 요소 누락: {label}"}
                )
                if not ok:
                    errors.append(f"{name}: 필수 요소 누락 - {label}")

    passed = len(errors) == 0
    return TestReport(passed=passed, checks=checks, errors=errors)
