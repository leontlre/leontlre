"""T1(생성 품질 강화) / T2(OCR·UI 인식) 테스트."""

import json
import sys
import types
import urllib.error
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.code_generator import CodeGenerator, STUB_MAIN_PY  # noqa: E402
from src.llm_client import OpenAICompatibleClient  # noqa: E402
from src.models import AutomationSpec, PromptBundle  # noqa: E402
from src.ocr_agent import OCRAgent, OCRResult, UIElement  # noqa: E402
from src.video_analyzer import VideoAnalyzer  # noqa: E402


class FakeResponse:
    def __init__(self, content: str) -> None:
        self._raw = json.dumps({"choices": [{"message": {"content": content}}]}).encode()

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *args: Any) -> bool:
        return False


def _spec() -> AutomationSpec:
    return AutomationSpec(spec_id="s", name="n", goal="g")


def _bundle() -> PromptBundle:
    return PromptBundle(system_prompt="system", user_prompt="user", checklist=[])


# ---------------- T1 ----------------


def test_parse_json_fenced_multi_file() -> None:
    """```json 펜스 안의 files 객체를 파싱한다."""
    response = (
        "```json\n"
        + json.dumps(
            {
                "files": {
                    "main.py": "import logging\nprint('main')\n",
                    "steps.py": "print('steps')\n",
                }
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    parsed = CodeGenerator()._parse_files(response)
    assert "print('main')" in parsed["main.py"]
    assert "print('steps')" in parsed["steps.py"]


def test_parse_header_variants() -> None:
    """**, File:, //等形式의 파일 헤더를 인식한다."""
    response = (
        "**main.py**\n```python\nprint('a')\n```\n"
        "File: steps.py\n```python\nprint('b')\n```\n"
        "// config.yaml\n```yaml\ndry_run: true\n```\n"
    )
    parsed = CodeGenerator()._parse_files(response)
    assert "print('a')" in parsed["main.py"]
    assert "print('b')" in parsed["steps.py"]
    assert "dry_run" in parsed["config.yaml"]


def test_parse_unnamed_python_blocks() -> None:
    """이름 없는 코드 블록은 순서대로 main.py, steps.py에 매핑된다."""
    response = "```python\nprint('first')\n```\n```python\nprint('second')\n```"
    parsed = CodeGenerator()._parse_files(response)
    assert "print('first')" in parsed["main.py"]
    assert "print('second')" in parsed["steps.py"]


def test_repair_prompt_and_regeneration() -> None:
    """정적 검사 실패 시 오류를 되먹여 재생성하고, 성공 시 루프를 종료한다."""
    calls: list = []

    class FlakyLLM:
        def chat(self, messages: Any) -> str:
            calls.append(messages)
            if len(calls) == 1:
                return "### main.py\n```python\nimport os\nos.system('x')\n```\n"
            return "### main.py\n```python\n" + STUB_MAIN_PY + "```\n"

    generated, report, attempts = CodeGenerator(FlakyLLM()).generate_until_valid(
        _bundle(), _spec(), max_attempts=3
    )
    assert report.passed is True
    assert attempts == 2
    assert generated.metadata["source"] == "llm"
    assert "재생성 지시" in calls[1][0]["content"]
    assert "이전 오류" in calls[1][1]["content"]
    assert "os.system" in calls[1][1]["content"]


def test_regeneration_stops_at_max_attempts() -> None:
    """계속 실패하면 최대 횟수에서 멈추고 오류를 기록한다."""
    calls: list = []

    class BrokenLLM:
        def chat(self, messages: Any) -> str:
            calls.append(messages)
            return "### main.py\n```python\nimport os\nos.system('x')\n```\n"

    generated, report, attempts = CodeGenerator(BrokenLLM()).generate_until_valid(
        _bundle(), _spec(), max_attempts=3
    )
    assert len(calls) == 3
    assert attempts == 3
    assert report.passed is False
    assert generated.metadata["final_passed"] is False
    assert generated.metadata["remaining_errors"]


def test_json_mode_400_falls_back_to_plain_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """model이 response_format을 거부하면 제거하고 재시도한다."""
    monkeypatch.setenv("LLM_API_KEY", "sk-test")
    seen: list = []

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        payload = json.loads(request.data.decode("utf-8"))
        seen.append(payload)
        if "response_format" in payload:
            raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, None)
        return FakeResponse("ok")

    client = OpenAICompatibleClient(json_mode=True, urlopen=fake_urlopen)
    assert client.chat([{"role": "user", "content": "p"}]) == "ok"
    assert "response_format" in seen[0]
    assert "response_format" not in seen[1]
    assert client.json_mode is False


# ---------------- T2 ----------------


def _fake_tesseract(languages: list, data: dict) -> types.ModuleType:
    module = types.ModuleType("pytesseract")
    module.Output = types.SimpleNamespace(DICT="DICT")
    module.get_languages = lambda config="": languages
    module.image_to_data = lambda image, lang=None, config=None, output_type=None: data
    return module


def test_ocr_agent_parses_words_and_ui_elements(monkeypatch: pytest.MonkeyPatch) -> None:
    """OCR 단어를 텍스트/신뢰도/UI 요소로 변환한다."""
    data = {
        "text": ["저장", "아이디:", "", "확인", " 데이터"],
        "conf": ["92", "81", "-1", "95", "70"],
        "left": [10, 10, 0, 200, 10],
        "top": [20, 50, 0, 20, 80],
        "width": [40, 60, 0, 40, 120],
        "height": [20, 20, 0, 20, 20],
    }
    monkeypatch.setitem(
        sys.modules, "pytesseract", _fake_tesseract(["eng", "kor"], data)
    )
    agent = OCRAgent(lang="kor+eng")
    result = agent.analyze_frame(__import__("numpy").zeros((100, 300, 3), dtype="uint8"))

    assert result.available is True
    assert result.language == "kor+eng"
    assert "저장" in result.text and "확인" in result.text
    assert result.confidence > 0.7
    kinds = {e.kind for e in result.ui_elements}
    assert "button" in kinds and "label" in kinds
    assert any(w.text == "저장" and w.bbox == [10, 20, 40, 20] for w in result.words)


def test_ocr_agent_language_fallback_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    """요청 언어가 없으면 사용 가능한 언어로 폴백하고 경고를 남긴다."""
    monkeypatch.setitem(
        sys.modules,
        "pytesseract",
        _fake_tesseract(["eng"], {"text": [], "conf": [], "left": [], "top": [], "width": [], "height": []}),
    )
    agent = OCRAgent(lang="kor+eng")
    status = agent.status()
    assert status["available"] is True
    assert status["language"] == "eng"
    assert any("미설치" in w for w in status["warnings"])


def test_ocr_agent_unavailable_is_graceful(monkeypatch: pytest.MonkeyPatch) -> None:
    """엔진이 없으면 예외 없이 available=False를 반환한다."""
    monkeypatch.setitem(sys.modules, "pytesseract", None)
    agent = OCRAgent()
    result = agent.analyze_frame(__import__("numpy").zeros((10, 10, 3), dtype="uint8"))
    assert result.available is False
    assert result.warnings


def test_video_analyzer_uses_injected_ocr() -> None:
    """주입된 OCR 결과가 프레임 메타에 반영된다."""

    class FakeOCR:
        def analyze_frame(self, frame: Any) -> OCRResult:
            return OCRResult(
                available=True,
                language="kor+eng",
                text="저장 버튼",
                confidence=0.9,
                ui_elements=[UIElement("button", "저장", [10, 20, 40, 20], 0.9)],
            )

    import cv2
    import numpy as np

    video = str(Path(__file__).parent / "_tmp_ocr_sample.avi")
    writer = cv2.VideoWriter(video, cv2.VideoWriter_fourcc(*"MJPG"), 10, (160, 120))
    assert writer.isOpened()
    for i in range(12):
        frame = np.full((120, 160, 3), 50, dtype=np.uint8)
        cv2.rectangle(frame, (i * 8, 20), (i * 8 + 50, 80), (200, 200, 200), -1)
        writer.write(frame)
    writer.release()
    try:
        analyzer = VideoAnalyzer(enable_frames=True, ocr_agent=FakeOCR())
        observations = analyzer.analyze(video, [], sample_interval=0.5)
        video_obs = [o for o in observations if o.source == "video"]
        assert video_obs
        ocr_meta = video_obs[0].metadata["ocr"]
        assert ocr_meta["available"] is True
        assert ocr_meta["ui_elements"][0]["label"] == "저장"
        assert "저장" in video_obs[0].metadata["ocr_text"]
    finally:
        Path(video).unlink(missing_ok=True)
