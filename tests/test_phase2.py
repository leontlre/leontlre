"""2단계(실제 연동) 테스트: LLM 클라이언트, 다중 파일 파싱, 실제 프레임 샘플링."""

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.code_generator import CodeGenerator  # noqa: E402
from src.event_collector import EventCollector  # noqa: E402
from src.llm_client import (  # noqa: E402
    LLMError,
    OpenAICompatibleClient,
    StubLLMClient,
    create_llm_client,
    llm_status,
)
from src.models import AutomationSpec, FrameObservation  # noqa: E402
from src.pipeline import run_pipeline  # noqa: E402
from src.process_miner import ProcessMiner  # noqa: E402
from src.prompt_builder import PromptBuilder  # noqa: E402
from src.video_analyzer import VideoAnalyzer  # noqa: E402


class FakeResponse:
    """urlopen 대체 응답."""

    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


def _chat_payload(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}]}


def test_create_client_auto_falls_back_when_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """키가 없으면 auto 모드가 스텁으로 폴백한다."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(create_llm_client("auto"), StubLLMClient)
    assert llm_status()["api_key_configured"] is False


def test_openai_client_parses_chat_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenAI 호환 응답에서 content를 추출한다."""
    monkeypatch.setenv("LLM_API_KEY", "sk-test-key")

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        assert request.full_url.endswith("/chat/completions")
        assert request.get_header("Authorization") == "Bearer sk-test-key"
        return FakeResponse(_chat_payload("hello from llm"))

    client = OpenAICompatibleClient(urlopen=fake_urlopen)
    assert client.generate("test prompt") == "hello from llm"
    assert client.name().startswith("openai-compatible:")


def test_openai_client_retries_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """일시 오류는 재시도 후 성공한다."""
    monkeypatch.setenv("LLM_API_KEY", "sk-test-key")
    calls = {"n": 0}

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary network error")
        return FakeResponse(_chat_payload("recovered"))

    client = OpenAICompatibleClient(max_retries=1, urlopen=fake_urlopen)
    assert client.generate("p") == "recovered"
    assert calls["n"] == 2


def test_openai_client_masks_key_in_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """오류 메시지에 API 키가 섞여도 마스킹된다."""
    secret = "sk-super-secret-12345"
    monkeypatch.setenv("LLM_API_KEY", secret)

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        raise RuntimeError(f"failed with {secret}")

    client = OpenAICompatibleClient(max_retries=0, urlopen=fake_urlopen)
    with pytest.raises(LLMError) as excinfo:
        client.generate("p")
    assert secret not in str(excinfo.value)
    assert "***" in str(excinfo.value)


def test_code_generator_parses_multiple_files() -> None:
    """파일명 헤더가 붙은 여러 코드 블록을 분리 저장한다."""
    response = (
        "### main.py\n```python\nprint('main')\n```\n"
        "### steps.py\n```python\nprint('steps')\n```\n"
    )

    class FakeLLM:
        def generate(self, prompt: str) -> str:
            return response

    spec = AutomationSpec(spec_id="s", name="n", goal="g")
    generated = CodeGenerator(llm_client=FakeLLM()).generate(
        PromptBuilder().build(spec), spec
    )
    assert "print('main')" in generated.files["main.py"]
    assert "print('steps')" in generated.files["steps.py"]
    assert generated.files["config.yaml"]  # 누락 파일은 기본값으로 채워짐


def test_code_generator_falls_back_on_llm_error() -> None:
    """LLM이 실패해도 파이프라인이 중단되지 않고 기본 코드를 반환한다."""

    class BrokenLLM:
        def generate(self, prompt: str) -> str:
            raise RuntimeError("api down")

    spec = AutomationSpec(spec_id="s", name="n", goal="g")
    generated = CodeGenerator(llm_client=BrokenLLM()).generate(
        PromptBuilder().build(spec), spec
    )
    assert "--dry-run" in generated.files["main.py"]
    assert "--approve" in generated.files["main.py"]


def test_video_observations_become_context_not_steps() -> None:
    """영상 관찰은 단계를 늘리지 않고 기존 단계의 근거로 붙는다."""
    collector = EventCollector()
    collector.add_mouse_click(1.0, 10, 10, "left", "App")
    observations = [
        FrameObservation(
            timestamp=1.1,
            source="video",
            description="video frame",
            metadata={"ocr_text": "저장", "frame_path": "frame.jpg"},
        ),
        FrameObservation(
            timestamp=1.2,
            source="video",
            description="[masked] 민감 구간",
            metadata={"masked": True},
        ),
    ]
    steps = ProcessMiner().mine(observations, collector.events)
    assert len(steps) == 1
    assert steps[0].source == "event"
    assert steps[0].metadata["video_context"][0]["ocr_text"] == "저장"
    assert all("[masked]" not in s.action for s in steps)


def test_frame_sampling_and_sensitive_masking(tmp_path: Path) -> None:
    """실제 영상에서 프레임을 샘플링하고 민감 구간은 이미지를 저장하지 않는다."""
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    video = tmp_path / "sample.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    assert writer.isOpened()
    for i in range(30):
        frame = np.full((240, 320, 3), 30, dtype=np.uint8)
        cv2.rectangle(frame, (i * 8, 40), (i * 8 + 60, 120), (200, 200, 200), -1)
        writer.write(frame)
    writer.release()

    collector = EventCollector()
    collector.add_mouse_click(0.2, 10, 10, "left", "Excel")
    collector.add_key(1.0, "secret", "네이버 - 로그인")  # 마스킹 대상
    collector.add_mouse_click(2.0, 20, 20, "left", "Excel")

    frames_dir = tmp_path / "frames"
    analyzer = VideoAnalyzer(enable_frames=True)
    observations = analyzer.analyze(
        str(video), collector.events, sample_interval=0.5, frames_dir=str(frames_dir)
    )

    video_obs = [o for o in observations if o.source == "video"]
    masked = [o for o in video_obs if o.metadata.get("masked")]
    saved = [o for o in video_obs if o.metadata.get("frame_path")]

    assert len(video_obs) >= 2
    assert len(masked) >= 1, "민감 시각 근처 프레임이 마스킹되어야 한다"
    assert len(saved) >= 1, "일반 프레임은 저장되어야 한다"
    assert all(not o.metadata.get("frame_path") for o in masked)
    assert all(Path(o.metadata["frame_path"]).exists() for o in saved)
    assert analyzer.frames_masked == len(masked)
    assert analyzer.frame_samples_saved == len(saved)


def test_pipeline_with_real_frames_and_stub_llm(tmp_path: Path) -> None:
    """영상+이벤트+스텁 LLM으로 전체 파이프라인이 완주한다."""
    cv2 = pytest.importorskip("cv2")
    import numpy as np

    video = tmp_path / "work.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    assert writer.isOpened()
    for i in range(20):
        frame = np.full((240, 320, 3), 40, dtype=np.uint8)
        cv2.rectangle(frame, (i * 10, 50), (i * 10 + 50, 130), (100, 180, 220), -1)
        writer.write(frame)
    writer.release()

    events = tmp_path / "events.jsonl"
    collector = EventCollector()
    collector.add_mouse_click(0.2, 12, 30, "left", "상품관리.xlsx - Excel")
    collector.add_window_focus(1.0, "네이버 - 로그인")
    collector.add_key(1.2, "pw", "네이버 - 로그인")
    collector.add_mouse_click(1.8, 200, 100, "left", "네이버 - 검색")
    collector.to_jsonl(str(events))

    out = tmp_path / "out"
    summary = run_pipeline(
        video_path=str(video),
        events_path=str(events),
        out_dir=str(out),
        llm_client=StubLLMClient(),
        enable_frames=True,
        llm_mode="stub",
    )
    assert summary["status"] == "success"
    assert summary["frame_samples_saved"] >= 1
    assert summary["frames_masked"] >= 1
    assert summary["llm_mode"] == "stub"
    assert (out / "observations.json").exists()
    assert (out / "generated" / "main.py").exists()
