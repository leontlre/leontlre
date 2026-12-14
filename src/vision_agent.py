"""T3: 멀티모달 Vision 분석 에이전트.

API 모드에서는 OpenAI 호환 Vision chat에 프레임 이미지를 전달해 행동 라벨을 받는다.
API가 없으면 OCR/프레임 차이를 이용한 규칙 기반 추론으로 폴백한다.
"""

import base64
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .ocr_agent import OCRResult

VISION_SYSTEM_PROMPT = (
    "당신은 PC 화면 녹화 프레임을 분석하는 Vision Analyst입니다. "
    "화면에서 관찰되는 사용자 행동만 JSON으로 출력하세요. "
    "추측하지 말고 보이는 근거(버튼 이름, 입력창, 창 제목)만 사용하세요. "
    '출력 형식: {"actions":[{"action":"click|input|scroll|observe",'
    '"target":"대상 이름","confidence":0.0~1.0,"evidence":"근거"}],'
    '"ui_summary":"화면 요약","confidence":0.0~1.0}'
)

ACTION_KEYWORDS: Dict[str, tuple] = {
    "click": ("click", "클릭", "선택", "누름"),
    "input": ("input", "입력", "write", "type"),
    "scroll": ("scroll", "스크롤"),
}


@dataclass
class ActionLabel:
    """프레임에서 관찰된 행동 라벨."""

    action: str
    target: str = ""
    confidence: float = 0.0
    evidence: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "target": self.target,
            "confidence": round(self.confidence, 3),
            "evidence": self.evidence,
        }


@dataclass
class VisionResult:
    """Vision 분석 결과."""

    source: str = "heuristic"
    available: bool = False
    actions: List[ActionLabel] = field(default_factory=list)
    ui_summary: str = ""
    confidence: float = 0.0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "available": self.available,
            "actions": [a.to_dict() for a in self.actions],
            "ui_summary": self.ui_summary,
            "confidence": round(self.confidence, 3),
            "warnings": list(self.warnings),
        }


class VisionAgent:
    """멀티모달 Vision 분석기 (API 우선, 규칙 기반 폴백)."""

    def __init__(
        self,
        mode: str = "auto",
        client: Optional[Any] = None,
        model: Optional[str] = None,
        min_confidence: float = 0.5,
    ) -> None:
        self.requested_mode = mode
        self.client = client
        self.model = model
        self.min_confidence = float(min_confidence)
        self.warnings: List[str] = []
        self._mode = "heuristic"
        if mode in ("api", "auto") and client is not None and callable(
            getattr(client, "chat_json", None)
        ):
            self._mode = "api"
        elif mode == "api":
            self.warnings.append("Vision API 클라이언트가 없어 규칙 기반으로 폴백합니다.")

    def status(self) -> Dict[str, Any]:
        return {
            "mode": self._mode,
            "requested_mode": self.requested_mode,
            "available": self._mode == "api",
            "model": self.model,
            "min_confidence": self.min_confidence,
            "warnings": list(self.warnings),
        }

    def analyze_frame(
        self,
        frame_bgr: Any,
        timestamp: float = 0.0,
        ocr_result: Optional[OCRResult] = None,
        diff_ratio: float = 0.0,
    ) -> VisionResult:
        """프레임 한 장을 분석해 행동 라벨을 반환한다."""
        if self._mode == "api":
            try:
                return self._analyze_api(frame_bgr, ocr_result)
            except Exception as exc:
                result = self._heuristic(ocr_result, diff_ratio, timestamp)
                result.warnings.append(
                    f"Vision API 실패, 규칙 기반 폴백: {type(exc).__name__}: {exc}"
                )
                return result
        return self._heuristic(ocr_result, diff_ratio, timestamp)

    def _analyze_api(self, frame_bgr: Any, ocr_result: Optional[OCRResult]) -> VisionResult:
        """이미지를 base64 data URL로 넣어 JSON 행동 라벨을 받는다."""
        import cv2

        ok, buffer = cv2.imencode(".jpg", frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if not ok:
            raise RuntimeError("프레임 인코딩 실패")
        image_url = "data:image/jpeg;base64," + base64.b64encode(buffer.tobytes()).decode()
        context = ""
        if ocr_result is not None and ocr_result.text:
            context = f"\n참고 OCR 텍스트: {ocr_result.text[:500]}"
        messages = [
            {"role": "system", "content": VISION_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "이 화면에서 관찰된 행동을 출력하세요." + context},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            },
        ]
        parsed = self.client.chat_json(messages)
        actions: List[ActionLabel] = []
        for item in parsed.get("actions") or []:
            if not isinstance(item, dict):
                continue
            actions.append(
                ActionLabel(
                    action=str(item.get("action") or "observe"),
                    target=str(item.get("target") or ""),
                    confidence=self._to_conf(item.get("confidence")),
                    evidence=str(item.get("evidence") or ""),
                )
            )
        return VisionResult(
            source="api",
            available=True,
            actions=actions,
            ui_summary=str(parsed.get("ui_summary") or ""),
            confidence=self._to_conf(parsed.get("confidence")),
            warnings=list(self.warnings),
        )

    def _heuristic(
        self,
        ocr_result: Optional[OCRResult],
        diff_ratio: float,
        timestamp: float,
    ) -> VisionResult:
        """OCR 요소와 프레임 변화로 행동을 추론한다."""
        result = VisionResult(source="heuristic", available=False, warnings=list(self.warnings))
        if ocr_result is None:
            result.ui_summary = "OCR 정보 없음"
            return result

        buttons = [e.label for e in ocr_result.ui_elements if e.kind == "button"]
        inputs = [e.label for e in ocr_result.ui_elements if e.kind == "input"]
        result.ui_summary = (
            f"버튼: {', '.join(buttons[:5]) or '없음'} / "
            f"입력창: {', '.join(inputs[:5]) or '없음'}"
        )

        if diff_ratio > 0.015 and buttons:
            result.actions.append(
                ActionLabel("click", buttons[0], 0.65, f"프레임 변화 {diff_ratio:.3f} + 버튼 '{buttons[0]}'")
            )
        elif diff_ratio > 0.015 and inputs:
            result.actions.append(
                ActionLabel("input", inputs[0], 0.6, f"프레임 변화 {diff_ratio:.3f} + 입력창 '{inputs[0]}'")
            )
        elif ocr_result.detected_apps:
            result.actions.append(
                ActionLabel("observe", ocr_result.detected_apps[0], 0.5, "앱 전환 감지")
            )
        else:
            result.actions.append(ActionLabel("observe", "", 0.4, "화면 변화 없음"))

        result.confidence = max((a.confidence for a in result.actions), default=0.0)
        return result

    @staticmethod
    def _to_conf(value: Any) -> float:
        try:
            conf = float(value)
        except (ValueError, TypeError):
            return 0.0
        return max(0.0, min(1.0, conf))
