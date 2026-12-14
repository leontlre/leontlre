"""T2: OCR 및 UI 요소 인식 에이전트.

pytesseract(Tesseract 엔진)와 cv2를 사용해 프레임에서 텍스트와 UI 요소를 추출한다.
엔진/라이브러리가 없어도 예외로 죽지 않고 available=False 상태를 반환한다.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BUTTON_KEYWORDS: tuple = (
    "저장",
    "확인",
    "로그인",
    "검색",
    "등록",
    "취소",
    "닫기",
    "적용",
    "submit",
    "save",
    "login",
    "search",
    "cancel",
    "ok",
    "apply",
)
APP_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "Excel": ("excel", "엑셀", "xlsx"),
    "Chrome": ("chrome", "크롬"),
    "Firefox": ("firefox", "파이어폭스"),
    "Naver": ("네이버", "naver"),
}
RECT_MIN_WIDTH = 40
RECT_MIN_HEIGHT = 8
RECT_MIN_ASPECT = 2.0
MAX_UI_ELEMENTS = 30


@dataclass
class OCRWord:
    """인식된 단어 하나."""

    text: str
    confidence: float
    bbox: List[int] = field(default_factory=list)  # [left, top, width, height]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "confidence": round(self.confidence, 3),
            "bbox": list(self.bbox),
        }


@dataclass
class UIElement:
    """인식된 UI 요소."""

    kind: str  # button | input | label | text
    label: str
    bbox: List[int]
    confidence: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "label": self.label,
            "bbox": list(self.bbox),
            "confidence": round(self.confidence, 3),
        }


@dataclass
class OCRResult:
    """한 프레임의 OCR/UI 인식 결과."""

    available: bool = False
    language: str = ""
    text: str = ""
    confidence: float = 0.0
    words: List[OCRWord] = field(default_factory=list)
    ui_elements: List[UIElement] = field(default_factory=list)
    detected_apps: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "available": self.available,
            "language": self.language,
            "text": self.text,
            "confidence": round(self.confidence, 3),
            "words": [w.to_dict() for w in self.words],
            "ui_elements": [e.to_dict() for e in self.ui_elements],
            "detected_apps": list(self.detected_apps),
            "warnings": list(self.warnings),
        }


class OCRAgent:
    """프레임에서 텍스트와 UI 요소를 인식하는 에이전트."""

    def __init__(
        self,
        lang: str = "kor+eng",
        min_confidence: float = 0.4,
        use_cv: bool = True,
    ) -> None:
        self.requested_lang = lang
        self.min_confidence = float(min_confidence)
        self.use_cv = bool(use_cv)
        self.language = ""
        self.warnings: List[str] = []
        self._tesseract: Any = None
        self._output_type: Any = None
        self._init_engine()

    def _init_engine(self) -> None:
        """pytesseract와 언어팩을 확인한다. 실패하면 경고만 남긴다."""
        try:
            import pytesseract  # optional

            # Python 래퍼만 있고 Tesseract 바이너리가 없으면 사용 불가로 처리
            version_check = getattr(pytesseract, "get_tesseract_version", None)
            try:
                if callable(version_check):
                    version_check()
            except Exception as exc:
                self.warnings.append(
                    f"Tesseract 엔진 사용 불가: {type(exc).__name__}: {exc}"
                )
                self._tesseract = None
                self._output_type = None
                return

            self._tesseract = pytesseract
            self._output_type = getattr(pytesseract, "Output", None)
            languages = []
            try:
                languages = list(pytesseract.get_languages(config=""))
            except Exception as exc:
                self.warnings.append(f"언어팩 조회 실패: {type(exc).__name__}")

            wanted = [p.strip() for p in self.requested_lang.split("+") if p.strip()]
            usable = [p for p in wanted if not languages or p in languages]
            if len(usable) < len(wanted):
                self.warnings.append(
                    f"요청 언어 {self.requested_lang} 중 미설치: "
                    f"{sorted(set(wanted) - set(usable))}"
                )
            self.language = "+".join(usable)
            if not self.language and languages:
                self.language = languages[0]
        except Exception as exc:
            self.warnings.append(f"pytesseract 사용 불가: {type(exc).__name__}: {exc}")

    def status(self) -> Dict[str, Any]:
        """엔진 상태를 키/비밀정보 없이 반환한다."""
        return {
            "available": self._tesseract is not None,
            "language": self.language,
            "requested_lang": self.requested_lang,
            "min_confidence": self.min_confidence,
            "warnings": list(self.warnings),
        }

    def analyze_path(self, path: str) -> OCRResult:
        """이미지 파일 경로를 읽어 분석한다."""
        try:
            import cv2

            image = cv2.imread(str(path))
            if image is None:
                return OCRResult(warnings=[f"이미지를 읽을 수 없음: {path}"])
            return self.analyze_frame(image)
        except Exception as exc:
            return OCRResult(warnings=[f"이미지 로드 실패: {type(exc).__name__}: {exc}"])

    def analyze_frame(self, frame_bgr: Any) -> OCRResult:
        """BGR 프레임(numpy array)에서 텍스트/UI 요소를 추출한다."""
        if self._tesseract is None:
            result = OCRResult()
            result.warnings = list(self.warnings) or ["OCR 엔진이 없습니다."]
            return result

        result = OCRResult(available=True, language=self.language, warnings=list(self.warnings))
        try:
            import cv2
            import numpy as np  # noqa: F401  (pytesseract가 배열을 받기 위해 필요)

            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            output_type = self._output_type.DICT if self._output_type is not None else None
            data = self._tesseract.image_to_data(
                rgb,
                lang=self.language or None,
                config="--psm 11",
                output_type=output_type,
            )
            words = self._parse_words(data)
            result.words = words
            result.text = " ".join(w.text for w in words).strip()
            result.confidence = (
                round(sum(w.confidence for w in words) / len(words) / 100.0, 3)
                if words
                else 0.0
            )
            result.ui_elements = self._elements_from_words(words)
            if self.use_cv:
                rectangles = self._rectangles(cv2, frame_bgr, words)
                existing = {tuple(e.bbox) for e in result.ui_elements}
                for bbox, label in rectangles:
                    if tuple(bbox) not in existing:
                        result.ui_elements.append(
                            UIElement("input", label, bbox, 0.6)
                        )
                result.ui_elements = result.ui_elements[:MAX_UI_ELEMENTS]
            result.detected_apps = self._detect_apps(result.text)
        except Exception as exc:
            result.warnings.append(f"OCR 분석 실패: {type(exc).__name__}: {exc}")
        return result

    def _parse_words(self, data: Any) -> List[OCRWord]:
        """pytesseract image_to_data 결과(DICT 또는 TSV 문자열)를 파싱한다."""
        words: List[OCRWord] = []
        if isinstance(data, dict):
            texts = data.get("text") or []
            confs = data.get("conf") or []
            lefts = data.get("left") or []
            tops = data.get("top") or []
            widths = data.get("width") or []
            heights = data.get("height") or []
            for i, text in enumerate(texts):
                name = str(text or "").strip()
                if not name:
                    continue
                conf = self._to_conf(confs[i] if i < len(confs) else 0)
                if conf < self.min_confidence * 100:
                    continue
                words.append(
                    OCRWord(
                        text=name,
                        confidence=conf,
                        bbox=[
                            int(lefts[i] if i < len(lefts) else 0),
                            int(tops[i] if i < len(tops) else 0),
                            int(widths[i] if i < len(widths) else 0),
                            int(heights[i] if i < len(heights) else 0),
                        ],
                    )
                )
            return words

        # TSV 문자열 폴백
        lines = str(data or "").splitlines()[1:]
        for line in lines:
            cols = line.split("\t")
            if len(cols) < 12:
                continue
            name = cols[11].strip()
            if not name:
                continue
            conf = self._to_conf(cols[10])
            if conf < self.min_confidence * 100:
                continue
            try:
                bbox = [int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9])]
            except ValueError:
                bbox = [0, 0, 0, 0]
            words.append(OCRWord(name, conf, bbox))
        return words

    @staticmethod
    def _to_conf(value: Any) -> float:
        try:
            conf = float(value)
        except (ValueError, TypeError):
            return 0.0
        return 0.0 if conf < 0 else conf

    @staticmethod
    def _elements_from_words(words: List[OCRWord]) -> List[UIElement]:
        """OCR 단어를 버튼/라벨/텍스트 요소로 분류한다."""
        elements: List[UIElement] = []
        for word in words:
            lower = word.text.lower()
            if any(k in lower for k in BUTTON_KEYWORDS):
                kind = "button"
            elif ":" in word.text or ":" in lower:
                kind = "label"
            else:
                kind = "text"
            elements.append(
                UIElement(kind, word.text, word.bbox, word.confidence / 100.0)
            )
        return elements

    @staticmethod
    def _rectangles(cv2: Any, frame: Any, words: List[OCRWord]) -> List[Tuple[List[int], str]]:
        """가로로 긴 사각형(입력창 후보)을 검출한다."""
        try:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray, 50, 150)
            contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        except Exception:
            return []

        found: List[Tuple[List[int], str]] = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w < RECT_MIN_WIDTH or h < RECT_MIN_HEIGHT:
                continue
            if w / max(h, 1) < RECT_MIN_ASPECT:
                continue
            label = ""
            for word in words:
                wx, wy, ww, wh = word.bbox
                if x <= wx <= x + w and y <= wy <= y + h and ww <= w and wh <= h:
                    label = word.text
                    break
            found.append(([x, y, w, h], label))
        return found[:MAX_UI_ELEMENTS]

    @staticmethod
    def _detect_apps(text: str) -> List[str]:
        """OCR 텍스트에서 사용 중인 앱을 추정한다."""
        lowered = (text or "").lower()
        return [app for app, keys in APP_KEYWORDS.items() if any(k in lowered for k in keys)]
