"""WORKFLOW VISION AI MVP 파이프라인의 영상 분석 모듈.

두 가지 모드를 지원한다.
1. 기본 모드: 이벤트를 프레임 관찰로 합성 (외부 의존성 없음, 기존 동작 유지)
2. 프레임 모드(enable_frames=True): cv2로 실제 영상을 샘플링해 관찰을 추가한다.

프레임 모드에서도 민감 구간(로그인 등)은 이미지를 저장하지 않고 마스킹한다.
cv2/pytesseract가 없으면 graceful fallback으로 기본 모드와 동일하게 동작한다.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .models import Event, FrameObservation
from .ocr_agent import OCRAgent, OCRResult
from .vision_agent import VisionAgent

MAX_FRAME_SAMPLES = 120
SENSITIVE_WINDOW_SEC = 0.5
ALIGN_WINDOW_SEC = 0.5
MIN_DIFF_RATIO = 0.015


class VideoAnalyzer:
    """비디오/이벤트를 기반으로 프레임 관찰(FrameObservation)을 생성하는 분석기."""

    def __init__(
        self,
        enable_frames: bool = False,
        ocr_agent: Optional[OCRAgent] = None,
        vision_agent: Optional[VisionAgent] = None,
    ) -> None:
        self.enable_frames = bool(enable_frames)
        self.ocr_agent = ocr_agent
        self.vision_agent = vision_agent
        self.frame_count: int = 0
        self.width: int = 0
        self.height: int = 0
        self.frame_samples_saved: int = 0
        self.frames_masked: int = 0

    def analyze(
        self,
        video_path: str,
        events: List[Event],
        sample_interval: float = 1.0,
        frames_dir: Optional[str] = None,
    ) -> List[FrameObservation]:
        """이벤트 관찰을 만들고, 요청되면 실제 프레임 관찰을 추가한다.

        Args:
            video_path: 영상 파일 경로 (없을 수 있음).
            events: 관찰할 이벤트 리스트.
            sample_interval: 프레임 샘플링 간격(초).
            frames_dir: 추출 프레임 저장 디렉터리 (선택).

        Returns:
            FrameObservation 리스트 (timestamp 오름차순).
        """
        observations = self._event_observations(events, sample_interval)
        video_meta = self._probe_video(video_path)

        if self.enable_frames and video_meta.get("available"):
            observations.extend(
                self._sample_frames(
                    video_path, events, sample_interval, frames_dir, video_meta
                )
            )
            observations.sort(key=lambda o: o.timestamp)

        for obs in observations:
            if "video" not in obs.metadata:
                obs.metadata["video"] = dict(video_meta)
            obs.metadata.setdefault("sample_interval", float(sample_interval))
        return observations

    def _event_observations(
        self, events: List[Event], sample_interval: float
    ) -> List[FrameObservation]:
        """이벤트를 사람이 읽을 수 있는 관찰로 변환한다."""
        observations: List[FrameObservation] = []
        for frame_index, ev in enumerate(sorted(events or [], key=lambda e: e.timestamp)):
            observations.append(
                FrameObservation(
                    timestamp=float(ev.timestamp),
                    frame_index=frame_index,
                    description=self._describe_event(ev),
                    source="event",
                    metadata={
                        "event_type": ev.event_type,
                        "window_title": ev.window_title,
                        "button": ev.button,
                        "key": ev.key,
                        "sensitive": ev.sensitive,
                    },
                )
            )
        return observations

    def _sample_frames(
        self,
        video_path: str,
        events: List[Event],
        sample_interval: float,
        frames_dir: Optional[str],
        video_meta: Dict[str, Any],
    ) -> List[FrameObservation]:
        """cv2로 영상을 샘플링해 프레임 관찰을 만든다. 실패 시 빈 리스트."""
        try:
            import cv2  # optional
        except Exception:
            return []

        observations: List[FrameObservation] = []
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            cap.release()
            return []

        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) or 10.0
        step = max(1, int(round(fps * max(sample_interval, 0.01))))
        output_dir = Path(frames_dir) if frames_dir else None
        if output_dir:
            output_dir.mkdir(parents=True, exist_ok=True)

        previous = None
        frame_number = 0
        sample_index = 0
        try:
            while sample_index < MAX_FRAME_SAMPLES:
                ok, frame = cap.read()
                if not ok:
                    break
                if frame_number % step != 0:
                    frame_number += 1
                    continue

                t = frame_number / fps
                sensitive = self._is_sensitive(t, events)
                if sensitive:
                    self.frames_masked += 1
                    observations.append(
                        FrameObservation(
                            timestamp=t,
                            frame_index=sample_index,
                            width=int(frame.shape[1]),
                            height=int(frame.shape[0]),
                            description="[masked] 민감 구간 프레임 (이미지 저장 안 함)",
                            source="video",
                            metadata={
                                "masked": True,
                                "video": dict(video_meta),
                                "aligned_event": self._aligned_event(t, events),
                            },
                        )
                    )
                    previous = self._small_gray(cv2, frame)
                    sample_index += 1
                    frame_number += 1
                    continue

                small = self._small_gray(cv2, frame)
                diff = 0.0 if previous is None else self._diff_ratio(cv2, previous, small)
                previous = small
                if diff < MIN_DIFF_RATIO and sample_index > 0:
                    frame_number += 1
                    continue  # 화면 변화 없음 → 중복 관찰 생략

                ocr_text, ocr_meta, ocr_result = self._recognize(cv2, frame)
                vision_meta: Dict[str, Any] = {}
                if self.vision_agent is not None:
                    try:
                        vision_meta = self.vision_agent.analyze_frame(
                            frame, t, ocr_result, diff
                        ).to_dict()
                    except Exception as exc:
                        vision_meta = {
                            "available": False,
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                frame_path = ""
                if output_dir:
                    target = output_dir / f"frame_{sample_index:04d}_{int(t * 1000)}ms.jpg"
                    try:
                        cv2.imwrite(str(target), frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                        frame_path = str(target)
                        self.frame_samples_saved += 1
                    except Exception:
                        frame_path = ""

                description = (
                    f"video frame #{sample_index} @ {t:.1f}s"
                    + (f": {ocr_text[:80]}" if ocr_text else ": (OCR 텍스트 없음)")
                )
                observations.append(
                    FrameObservation(
                        timestamp=t,
                        frame_index=sample_index,
                        width=int(frame.shape[1]),
                        height=int(frame.shape[0]),
                        description=description,
                        source="video",
                        metadata={
                            "masked": False,
                            "frame_path": frame_path,
                            "diff_ratio": round(diff, 5),
                            "mean_brightness": round(float(cv2.mean(small)[0]), 2),
                            "ocr_text": ocr_text,
                            "ocr": ocr_meta,
                            "vision": vision_meta,
                            "aligned_event": self._aligned_event(t, events),
                            "video": dict(video_meta),
                        },
                    )
                )
                sample_index += 1
                frame_number += 1
        finally:
            cap.release()
        return observations

    @staticmethod
    def _small_gray(cv2: Any, frame: Any) -> Any:
        """비교/OCR용 회색축소 프레임."""
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return cv2.resize(gray, (160, 90))

    @staticmethod
    def _diff_ratio(cv2: Any, a: Any, b: Any) -> float:
        """두 프레임의 평균 차이(0~1)."""
        return float(cv2.mean(cv2.absdiff(a, b))[0]) / 255.0

    def _recognize(
        self, cv2: Any, frame: Any
    ) -> Tuple[str, Dict[str, Any], Optional[OCRResult]]:
        """OCRAgent가 있으면 텍스트+UI 요소를, 없으면 기존 OCR 폴백을 사용한다."""
        if self.ocr_agent is not None:
            try:
                result = self.ocr_agent.analyze_frame(frame)
                meta = {
                    "available": result.available,
                    "confidence": result.confidence,
                    "ui_elements": [e.to_dict() for e in result.ui_elements],
                    "detected_apps": result.detected_apps,
                    "warnings": result.warnings,
                }
                return result.text, meta, result
            except Exception as exc:
                return "", {"available": False, "error": f"{type(exc).__name__}: {exc}"}, None
        return self._ocr(cv2, frame), {"available": False, "source": "fallback"}, None

    @staticmethod
    def _ocr(cv2: Any, frame: Any) -> str:
        """pytesseract가 있으면 OCR 텍스트를 반환한다. 없으면 빈 문자열."""
        try:
            import pytesseract  # optional
            from PIL import Image  # optional

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            return str(pytesseract.image_to_string(Image.fromarray(rgb))).strip()[:500]
        except Exception:
            return ""

    @staticmethod
    def _is_sensitive(t: float, events: List[Event]) -> bool:
        """해당 시각 근처에 민감 이벤트가 있으면 True."""
        return any(
            bool(e.sensitive) and abs(float(e.timestamp) - t) <= SENSITIVE_WINDOW_SEC
            for e in events or []
        )

    @staticmethod
    def _aligned_event(t: float, events: List[Event]) -> Optional[Dict[str, Any]]:
        """가장 가까운 이벤트를 ±0.5초 내에서 찾는다."""
        nearest: Optional[Event] = None
        best = float("inf")
        for ev in events or []:
            delta = abs(float(ev.timestamp) - t)
            if delta < best:
                best, nearest = delta, ev
        return nearest.to_dict() if nearest is not None and best <= ALIGN_WINDOW_SEC else None

    @staticmethod
    def _describe_event(ev: Event) -> str:
        """이벤트를 사람이 읽을 수 있는 관찰 설명으로 변환한다."""
        if ev.event_type == "mouse_click":
            return f"mouse_click on {ev.window_title} button={ev.button} at ({ev.x},{ev.y})"
        if ev.event_type == "key":
            return f"key {ev.key} on {ev.window_title}"
        if ev.event_type == "clipboard":
            return f"clipboard {ev.action} length={ev.length} on {ev.window_title}"
        if ev.event_type == "window_focus":
            return f"window_focus {ev.window_title}"
        return f"{ev.event_type} on {ev.window_title}"

    def _probe_video(self, video_path: str) -> Dict[str, Any]:
        """cv2(optional)로 영상 메타를 읽는다. 실패 시 오류 메타를 반환한다."""
        meta: Dict[str, Any] = {
            "available": False,
            "frame_count": 0,
            "width": 0,
            "height": 0,
            "error": None,
        }
        if not video_path:
            return meta
        try:
            import cv2  # optional import

            cap = cv2.VideoCapture(str(video_path))
            if cap.isOpened():
                meta["available"] = True
                meta["frame_count"] = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                meta["width"] = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                meta["height"] = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                cap.release()
            else:
                meta["error"] = "video file could not be opened"
        except Exception as exc:  # 절대 예외로 죽지 않는다
            meta["error"] = f"{type(exc).__name__}: {exc}"
        self.frame_count = int(meta["frame_count"])
        self.width = int(meta["width"])
        self.height = int(meta["height"])
        return meta
