"""T7(QA·샌드박스) / T8(파일럿) 테스트."""

import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cases.pilot_excel_web.run_pilot import run as run_pilot  # noqa: E402
from src.approval import ApprovalStore  # noqa: E402
from src.code_generator import STUB_MAIN_PY, CodeGenerator  # noqa: E402
from src.models import AutomationSpec, PromptBundle, SpecStep  # noqa: E402
from src.qa_agent import QAAgent  # noqa: E402
from src.sandbox import SandboxRunner  # noqa: E402


def _stub_generated() -> Any:
    spec = AutomationSpec(spec_id="s", name="n", goal="g")
    return CodeGenerator().generate(PromptBuilderBundle(), spec)


class PromptBuilderBundle:
    """최소 프롬프트 번들 대체."""

    system_prompt = "s"
    user_prompt = "u"
    checklist = []


def test_qa_review_detects_p0_and_reports_coverage() -> None:
    spec = AutomationSpec(
        spec_id="s",
        name="n",
        goal="g",
        steps=[SpecStep(step_id="1", action="Click left", confidence=0.9)],
    )
    report = QAAgent().review(_stub_generated(), spec)
    assert report.passed is True
    assert report.step_coverage == 1.0  # 스텁 steps.py에 "Click left"가 있음

    # 코드에 없는 액션은 커버리지 미달로 P1 이슈가 된다
    unmatched = AutomationSpec(
        spec_id="s",
        name="n",
        goal="g",
        steps=[SpecStep(step_id="1", action="Login to portal", confidence=0.9)],
    )
    unmatched_report = QAAgent().review(_stub_generated(), unmatched)
    assert unmatched_report.step_coverage == 0.0
    assert any(i.check == "coverage" for i in unmatched_report.issues)

    bad = type(_stub_generated())(
        files={"main.py": "import os\nos.system('x')\n"}, metadata={}
    )
    bad_report = QAAgent().review(bad, spec)
    assert bad_report.passed is False
    assert any(i.severity == "P0" and i.check == "safety" for i in bad_report.issues)
    assert any(i.check == "forbidden" for i in bad_report.issues)
    assert "P0/safety" in bad_report.repair_text()


def test_sandbox_blocked_without_approval(tmp_path: Path) -> None:
    store = ApprovalStore(str(tmp_path / "decisions.jsonl"))
    runner = SandboxRunner(approval_store=store)
    result = runner.run(_stub_generated(), "code_x", dry_run=True)
    assert result.status == "blocked"
    assert "승인" in result.reason


def test_sandbox_runs_dry_run_and_captures_output() -> None:
    runner = SandboxRunner(require_approval=False, timeout_sec=10)
    result = runner.run(_stub_generated(), "code_x", dry_run=True)
    assert result.status == "pass"
    assert result.return_code == 0
    assert "main.py" in result.files_written
    assert result.output_hash
    assert "--dry-run" in result.command


def test_sandbox_timeout_is_reported() -> None:
    generated = type(_stub_generated())(
        files={"main.py": "import time\ntime.sleep(10)\n"}, metadata={}
    )
    result = SandboxRunner(require_approval=False, timeout_sec=1).run(
        generated, "code_timeout", dry_run=True
    )
    assert result.status == "timeout"


def test_code_generator_feeds_qa_issues_back() -> None:
    calls: list = []

    class FakeQA:
        def review(self, generated: Any, spec: Any, sandbox_result: Any = None) -> Any:
            calls.append(generated)
            if len(calls) == 1:
                return type("R", (), {
                    "passed": False,
                    "issues": [type("I", (), {
                        "severity": "P0",
                        "check": "coverage",
                        "message": "QA 실패: 단계 누락",
                        "to_dict": lambda self: {},
                    })()],
                    "repair_text": lambda self: "QA 실패: 단계 누락",
                    "step_coverage": 0.0,
                    "to_dict": lambda self: {},
                })()
            return type("R", (), {
                "passed": True,
                "issues": [],
                "repair_text": lambda self: "",
                "step_coverage": 1.0,
                "to_dict": lambda self: {},
            })()

    spec = AutomationSpec(spec_id="s", name="n", goal="g")
    seen: list = []

    class FakeLLM:
        def generate(self, prompt: str) -> str:
            seen.append(prompt)
            return "```python\n" + STUB_MAIN_PY + "```"

    generated, report, attempts = CodeGenerator(FakeLLM()).generate_until_valid(
        PromptBundle(system_prompt="s", user_prompt="u", checklist=[]),
        spec,
        max_attempts=3,
        qa_agent=FakeQA(),
    )
    assert attempts == 2
    assert report.passed is True
    assert "QA 실패" in seen[1]
    assert generated.metadata["qa_passed"] is True


def test_pilot_runs_and_passes(tmp_path: Path) -> None:
    report = run_pilot(out_dir=str(tmp_path))
    assert report["passed"] is True, report
    assert report["coverage"] >= 0.7
    assert report["checks"]["pipeline_success"] is True
    assert report["checks"]["audit_chain"] is True
    assert (tmp_path / "pilot_report.json").exists()
    assert report["db_counts"]["events"] > 0
    assert report["sandbox_status"] == "pass"
    assert report["checks"]["sandbox_pass"] is True
