"""T3(멀티모달 Vision) / T4(녹화·이벤트 훅) 테스트."""

import sys
import types
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import recorder as recorder_module  # noqa: E402
from src.event_collector import EventCollector  # noqa: E402
from src.models import Event  # noqa: E402
from src.ocr_agent import OCRResult, UIElement  # noqa: E402
from src.record import main as record_main, parse_regions  # noqa: E402
from src.recorder import DesktopRecorder, EventHook  # noqa: E402
from src.vision_agent import VisionAgent  # noqa: E402


# ---------------- T3 ----------------


def test_vision_heuristic_detects_click() -> None:
    """버튼 + 프레임 변화가 있으면 click 행동을 추론한다."""
    ocr = OCRResult(
        available=True,
        text="저장",
        ui_elements=[UIElement("button", "저장", [10, 10, 40, 20], 0.9)],
    )
    result = VisionAgent(mode="heuristic").analyze_frame(
        None, ocr_result=ocr, diff_ratio=0.08
    )
    assert result.source == "heuristic"
    assert result.actions[0].action == "click"
    assert result.actions[0].target == "저장"
    assert result.actions[0].confidence >= 0.6


def test_vision_api_parses_actions_and_image_payload() -> None:
    """API 모드는 이미지 data URL을 보내고 JSON 행동을 파싱한다."""
    seen: list = []

    class FakeClient:
        def chat_json(self, messages: Any) -> dict:
            seen.append(messages)
            return {
                "actions": [
                    {
                        "action": "click",
                        "target": "저장 버튼",
                        "confidence": 0.93,
                        "evidence": "저장 버튼이 강조됨",
                    }
                ],
                "ui_summary": "엑셀 화면",
                "confidence": 0.9,
            }

    import numpy as np

    agent = VisionAgent(mode="api", client=FakeClient(), model="gpt-4o")
    result = agent.analyze_frame(np.zeros((60, 80, 3), dtype="uint8"))
    assert result.source == "api"
    assert result.available is True
    assert result.actions[0].target == "저장 버튼"
    assert result.confidence == 0.9
    content = seen[0][1]["content"]
    assert any(
        "data:image/jpeg;base64," in str(part.get("image_url", {}).get("url", ""))
        for part in content
        if isinstance(part, dict)
    )


def test_vision_api_failure_falls_back_to_heuristic() -> None:
    """API 실패 시 규칙 기반 결과를 반환하고 경고를 남긴다."""

    class BrokenClient:
        def chat_json(self, messages: Any) -> dict:
            raise RuntimeError("api down")

    import numpy as np

    agent = VisionAgent(mode="api", client=BrokenClient())
    result = agent.analyze_frame(np.zeros((20, 20, 3), dtype="uint8"))
    assert result.source == "heuristic"
    assert any("API 실패" in w for w in result.warnings)


def test_video_analyzer_attaches_vision_metadata() -> None:
    """Vision 결과가 프레임 메타에 저장된다."""
    import cv2
    import numpy as np

    from src.video_analyzer import VideoAnalyzer

    class FakeVision:
        def analyze_frame(self, frame: Any, t: float, ocr: Any, diff: float) -> Any:
            return types.SimpleNamespace(
                to_dict=lambda: {
                    "source": "heuristic",
                    "actions": [{"action": "observe", "target": "Excel"}],
                }
            )

    video = str(Path(__file__).parent / "_tmp_vision.avi")
    writer = cv2.VideoWriter(video, cv2.VideoWriter_fourcc(*"MJPG"), 10, (160, 120))
    assert writer.isOpened()
    for i in range(12):
        frame = np.full((120, 160, 3), 50, dtype=np.uint8)
        cv2.rectangle(frame, (i * 8, 20), (i * 8 + 50, 80), (200, 200, 200), -1)
        writer.write(frame)
    writer.release()
    try:
        observations = VideoAnalyzer(enable_frames=True, vision_agent=FakeVision()).analyze(
            video, [], sample_interval=0.5
        )
        video_obs = [o for o in observations if o.source == "video"]
        assert video_obs
        assert video_obs[0].metadata["vision"]["actions"][0]["action"] == "observe"
    finally:
        Path(video).unlink(missing_ok=True)


# ---------------- T4 ----------------


def test_parse_regions() -> None:
    assert parse_regions("0,0,300,200;10,20,30,40") == [
        [0, 0, 300, 200],
        [10, 20, 30, 40],
    ]
    assert parse_regions("bad;1,2,3") == []


def test_event_hook_masks_sensitive_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """로그인 창에서 훅이 잡은 키 입력은 마스킹된다."""
    listeners: list = []

    class FakeListener:
        def __init__(self, on_click=None, on_press=None) -> None:
            self.on_click = on_click
            self.on_press = on_press
            listeners.append(self)

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

    mouse_mod = types.ModuleType("pynput.mouse")
    mouse_mod.Listener = FakeListener
    keyboard_mod = types.ModuleType("pynput.keyboard")
    keyboard_mod.Listener = FakeListener
    pynput_mod = types.ModuleType("pynput")
    pynput_mod.mouse = mouse_mod
    pynput_mod.keyboard = keyboard_mod
    monkeypatch.setitem(sys.modules, "pynput", pynput_mod)
    monkeypatch.setitem(sys.modules, "pynput.mouse", mouse_mod)
    monkeypatch.setitem(sys.modules, "pynput.keyboard", keyboard_mod)
    monkeypatch.setattr(recorder_module, "_foreground_title", lambda: "네이버 - 로그인")

    hook = EventHook(poll_interval=2.0)
    hook.start()
    hook._keyboard.on_press("a")
    hook._mouse.on_click(12, 34, types.SimpleNamespace(name="left"), True)
    hook.stop()

    keys = [e for e in hook.events if e.event_type == "key"]
    clicks = [e for e in hook.events if e.event_type == "mouse_click"]
    assert keys and keys[0].key == "***" and keys[0].sensitive is True
    assert clicks and clicks[0].x == 12 and clicks[0].sensitive is True


def test_desktop_recorder_writes_frames_events_and_excludes_region(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """가짜 grabber/writer로 프레임·이벤트 저장과 영역 제외를 검증한다."""
    from PIL import Image

    captured: list = []

    class FakeWriter:
        def __init__(self, path: str, fps: int, size: Any) -> None:
            self.path, self.fps, self.size = path, fps, size

        def isOpened(self) -> bool:
            return True

        def write(self, frame: Any) -> None:
            captured.append(frame.copy())

        def release(self) -> None:
            pass

    def fake_grabber() -> Any:
        return Image.new("RGB", (160, 120), (120, 130, 140))

    events_collector = EventCollector()
    events_collector.add_key(0.1, "Enter", "App")
    monkeypatch.setattr(
        recorder_module.EventHook, "start", lambda self: None
    )
    monkeypatch.setattr(recorder_module.EventHook, "stop", lambda self: None)
    monkeypatch.setattr(
        recorder_module.EventHook,
        "events",
        property(lambda self: events_collector.events),
    )
    monkeypatch.setattr(recorder_module.EventHook, "collector", events_collector, raising=False)

    video = tmp_path / "session.avi"
    rec = DesktopRecorder(
        fps=10,
        exclude_regions=[[0, 0, 40, 30]],
        grabber=fake_grabber,
        writer_factory=lambda p, f, s: FakeWriter(p, f, s),
    )
    summary = rec.record(str(video), 0.2)

    assert summary["frames"] > 0
    assert captured
    assert (captured[0][0:30, 0:40] == 0).all(), "제외 영역은 검은색으로 지워져야 함"
    assert Path(summary["events"]).exists()
    assert summary["events_count"] == 1
    assert not summary["errors"]


def test_record_cli_requires_confirm() -> None:
    """명시적 확인 없이는 녹화를 시작하지 않는다."""
    assert record_main(["--seconds", "1"]) == 2
