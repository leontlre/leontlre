"""WORKFLOW VISION AI MVP 파이프라인 테스트."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.business_analyst import BusinessAnalyst
from src.code_generator import CodeGenerator
from src.event_collector import EventCollector
from src.models import AutomationSpec, GeneratedCode, PromptBundle, SpecStep
from src.pipeline import run_pipeline
from src.process_miner import ProcessMiner
from src.prompt_builder import PromptBuilder
from src.samples.make_sample import write_sample_events
from src.static_check import static_check


def test_event_masking_sensitive_key() -> None:
    """로그인 윈도우 키 입력은 마스킹되고 sensitive 플래그가 설정된다."""
    collector = EventCollector()
    collector.add_key(1.0, "a", "네이버 - 로그인")
    events = collector.events
    assert len(events) == 1
    assert events[0].event_type == "key"
    assert events[0].sensitive is True
    assert events[0].key == "***"


def test_event_sorting_and_jsonl_roundtrip(tmp_path: Path) -> None:
    """이벤트가 시간순으로 정렬되고 JSONL 왕복이 동작한다."""
    collector = EventCollector()
    collector.add_window_focus(3.0, "App")
    collector.add_mouse_click(1.0, 10, 20, "left", "App")
    collector.add_key(2.0, "Enter", "App")
    assert [e.timestamp for e in collector.events] == [1.0, 2.0, 3.0]

    p = tmp_path / "events.jsonl"
    collector.to_jsonl(p)
    loaded = EventCollector.load_jsonl(p)
    assert len(loaded) == 3
    assert [e.timestamp for e in loaded] == [1.0, 2.0, 3.0]


def test_process_miner_repeat_detection() -> None:
    """연속 동일 액션 3회는 repeat=3 으로 감지된다."""
    collector = EventCollector()
    collector.add_mouse_click(0.0, 10, 10, "left", "App")
    collector.add_mouse_click(1.0, 10, 10, "left", "App")
    collector.add_mouse_click(2.0, 10, 10, "left", "App")
    collector.add_key(3.0, "Enter", "App")
    steps = ProcessMiner().mine([], collector.events)
    assert len(steps) == 2
    assert steps[0].action == "Click left"
    assert steps[0].repeat == 3
    assert steps[0].source == "event"
    assert steps[1].repeat == 1


def test_business_analyst_question_generation_and_apply() -> None:
    """비즈니스 분석가 질문 생성 및 답변 반영이 동작한다."""
    ba = BusinessAnalyst()
    spec = AutomationSpec(spec_id="spec_001", name="demo", goal="데이터 자동화")
    updated, questions = ba.review(spec)
    ids = {q.id for q in questions}
    assert "q_input_path" in ids
    assert "q_output_path" in ids
    answered = ba.apply_answers(
        updated,
        {"q_input_path": "C:/data/in.xlsx", "q_output_path": "C:/data/out.xlsx"},
    )
    assert answered.input_path == "C:/data/in.xlsx"
    assert answered.output_path == "C:/data/out.xlsx"


def test_prompt_builder_safety_rules() -> None:
    """프롬프트에 안전 규칙이 포함된다."""
    spec = AutomationSpec(
        spec_id="spec_001",
        name="demo",
        goal="demo",
        steps=[SpecStep(step_id="step_1", action="Click left")],
    )
    bundle = PromptBuilder().build(spec)
    text = bundle.system_prompt + "\n" + bundle.user_prompt + "\n" + "\n".join(bundle.checklist)
    for token in ("--dry-run", "--approve", "타임아웃", "최소권한", "로그", "승인 게이트"):
        assert token in text, f"missing token: {token}"


def test_static_check_detects_failure() -> None:
    """금지 패턴이 있으면 정적 검사가 실패한다."""
    gen = GeneratedCode(files={"main.py": "import os\nos.system('echo hi')\n"})
    report = static_check(gen)
    assert report.passed is False
    assert len(report.errors) > 0


def test_static_check_stub_generated_code_passes() -> None:
    """스텁 생성 코드는 정적 검사를 통과해야 한다."""
    generated = CodeGenerator().generate(
        PromptBundle(system_prompt="s", user_prompt="u", checklist=[]),
        AutomationSpec(spec_id="spec_001", name="demo", goal="g"),
    )
    report = static_check(generated)
    assert report.passed is True


def test_full_pipeline_writes_artifacts(tmp_path: Path) -> None:
    """전체 파이프라인 실행 후 산출물이 존재하는지 확인한다."""
    events_path = tmp_path / "sample_events.jsonl"
    write_sample_events(str(events_path))
    out_dir = tmp_path / "out"
    summary = run_pipeline(
        video_path=None,
        events_path=str(events_path),
        answers=None,
        out_dir=str(out_dir),
    )
    assert summary["status"] == "success"
    for name in (
        "spec.yaml",
        "questions.json",
        "prompts.json",
        "test_report.json",
        "pipeline_summary.json",
    ):
        assert (out_dir / name).exists(), f"missing artifact: {name}"
    assert (out_dir / "generated" / "main.py").exists()
    report = summary["test_report"]
    assert report is not None
    assert report["passed"] is True
