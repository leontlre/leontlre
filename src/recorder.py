"""T4: Windows 데스크톱 녹화 + 마우스/키보드/창전환 이벤트 훅.

주의: 이 모듈은 사용자가 명시적으로 CLI를 실행했을 때만 녹화를 시작한다.
자동 실행/백그라운드 상시 녹화를 하지 않으며, 수집 이벤트는 로컬에만 저장한다.
비밀번호/로그인 창의 키 입력은 마스킹하고, 지정 영역은 프레임에서 검은색으로 지운다.
"""

import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .event_collector import EventCollector, is_sensitive_window


def _foreground_title() -> str:
    """현재 포커스 창 제목을 반환한다(Windows). 실패 시 빈 문자열."""
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        return str(win32gui.GetWindowText(hwnd) or "")
    except Exception:
        return ""


class EventHook:
    """pynput 리스너로 이벤트를 수집한다."""

    def __init__(
        self,
        collector: Optional[EventCollector] = None,
        poll_interval: float = 0.5,
    ) -> None:
        self.collector = collector or EventCollector()
        self.poll_interval = float(poll_interval)
        self._lock = threading.Lock()
        self._started_at = 0.0
        self._mouse: Any = None
        self._keyboard: Any = None
        self._poll_thread: Optional[threading.Thread] = None
        self._running = False
        self._last_title = ""
        self.errors: List[str] = []

    @property
    def events(self) -> List[Any]:
        return self.collector.events

    def start(self) -> None:
        """리스너와 창 제목 폴링을 시작한다."""
        from pynput import keyboard, mouse  # lazy import (테스트/비Windows 대응)

        self._started_at = time.time()
        self._running = True
        self._mouse = mouse.Listener(
            on_click=self._on_click,
        )
        self._keyboard = keyboard.Listener(
            on_press=self._on_press,
        )
        self._mouse.start()
        self._keyboard.start()
        self._poll_thread = threading.Thread(target=self._poll_window, daemon=True)
        self._poll_thread.start()

    def stop(self) -> None:
        """리스너를 중지한다."""
        self._running = False
        for listener in (self._mouse, self._keyboard):
            if listener is not None:
                try:
                    listener.stop()
                except Exception as exc:
                    self.errors.append(f"listener_stop: {type(exc).__name__}: {exc}")
        if self._poll_thread is not None:
            self._poll_thread.join(timeout=2.0)

    def _t(self) -> float:
        return max(0.0, time.time() - self._started_at)

    def _on_click(self, x: float, y: float, button: Any, pressed: bool) -> None:
        if not pressed or not self._running:
            return
        title = _foreground_title()
        try:
            with self._lock:
                self.collector.add_mouse_click(
                    self._t(), int(x), int(y), getattr(button, "name", str(button)), title
                )
        except Exception as exc:
            self.errors.append(f"mouse_event: {type(exc).__name__}: {exc}")

    def _on_press(self, key: Any) -> None:
        if not self._running:
            return
        title = _foreground_title()
        try:
            name = getattr(key, "name", None) or str(key).strip("'")
            with self._lock:
                self.collector.add_key(self._t(), name, title)
        except Exception as exc:
            self.errors.append(f"key_event: {type(exc).__name__}: {exc}")

    def _poll_window(self) -> None:
        while self._running:
            try:
                title = _foreground_title()
                if title and title != self._last_title:
                    self._last_title = title
                    with self._lock:
                        self.collector.add_window_focus(self._t(), title)
            except Exception as exc:
                self.errors.append(f"window_poll: {type(exc).__name__}: {exc}")
            time.sleep(self.poll_interval)


class DesktopRecorder:
    """화면 프레임 + 이벤트를 함께 녹화한다."""

    def __init__(
        self,
        fps: int = 10,
        exclude_regions: Optional[List[List[int]]] = None,
        max_duration: float = 600.0,
        grabber: Optional[Callable[[], Any]] = None,
        writer_factory: Optional[Callable[[str, int, Tuple[int, int]], Any]] = None,
    ) -> None:
        self.fps = max(1, int(fps))
        self.exclude_regions = list(exclude_regions or [])
        self.max_duration = float(max_duration)
        self._grabber = grabber
        self._writer_factory = writer_factory
        self.hook = EventHook()
        self._stop_event = threading.Event()
        self._capture_thread: Optional[threading.Thread] = None
        self._writer: Any = None
        self.frames_written = 0
        self.errors: List[str] = []

    def start(self, video_path: str) -> None:
        """녹화를 시작한다. 호출자가 명시적으로 실행해야 한다."""
        import cv2
        import numpy as np
        from PIL import ImageGrab

        grabber = self._grabber or (lambda: ImageGrab.grab())
        first = grabber()
        width, height = int(first.width), int(first.height)
        target = Path(video_path)
        target.parent.mkdir(parents=True, exist_ok=True)

        if self._writer_factory is not None:
            writer = self._writer_factory(str(target), self.fps, (width, height))
        else:
            writer = cv2.VideoWriter(
                str(target),
                cv2.VideoWriter_fourcc(*"MJPG"),
                self.fps,
                (width, height),
            )
        if writer is None or (hasattr(writer, "isOpened") and not writer.isOpened()):
            raise RuntimeError("영상 Writer를 열 수 없습니다.")

        self._writer = writer
        self._stop_event.clear()
        self.frames_written = 0
        self.hook.start()
        self._capture_thread = threading.Thread(
            target=self._capture_loop,
            args=(grabber, cv2, np),
            daemon=True,
        )
        self._capture_thread.start()

    def _capture_loop(self, grabber: Callable[[], Any], cv2: Any, np: Any) -> None:
        started = time.time()
        interval = 1.0 / self.fps
        try:
            while not self._stop_event.is_set():
                loop_start = time.time()
                if loop_start - started > self.max_duration:
                    self.errors.append("max_duration 초과로 녹화를 종료했습니다.")
                    break
                frame = np.array(grabber())
                if frame.ndim == 3 and frame.shape[2] == 3:
                    frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
                for region in self.exclude_regions:
                    if len(region) != 4:
                        continue
                    x, y, w, h = (int(v) for v in region)
                    frame[max(0, y) : y + h, max(0, x) : x + w] = 0
                self._writer.write(frame)
                self.frames_written += 1
                elapsed = time.time() - loop_start
                if elapsed < interval:
                    self._stop_event.wait(interval - elapsed)
        except Exception as exc:
            self.errors.append(f"capture_loop: {type(exc).__name__}: {exc}")
        finally:
            try:
                self._writer.release()
            except Exception:
                pass

    def stop(self, video_path: str) -> Dict[str, Any]:
        """녹화를 종료하고 이벤트 JSONL을 저장한다."""
        self._stop_event.set()
        self.hook.stop()
        if self._capture_thread is not None:
            self._capture_thread.join(timeout=3.0)

        events_path = Path(video_path).with_suffix(".events.jsonl")
        try:
            self.hook.collector.to_jsonl(str(events_path))
        except Exception as exc:
            self.errors.append(f"events_save: {type(exc).__name__}: {exc}")

        sensitive_count = sum(1 for e in self.hook.events if getattr(e, "sensitive", False))
        return {
            "video": str(video_path),
            "events": str(events_path),
            "frames": self.frames_written,
            "events_count": len(self.hook.events),
            "sensitive_events": sensitive_count,
            "errors": list(self.errors) + list(self.hook.errors),
        }

    def record(self, video_path: str, seconds: float) -> Dict[str, Any]:
        """지정 시간 동안 녹화하는 편의 메서드."""
        self.start(video_path)
        time.sleep(max(0.1, float(seconds)))
        return self.stop(video_path)
