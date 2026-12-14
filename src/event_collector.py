"""WORKFLOW VISION AI MVP 파이프라인의 이벤트 수집 모듈."""

import json
from pathlib import Path
from typing import List

from .models import Event

SENSITIVE_KEYWORDS: tuple = (
    "password",
    "비밀번호",
    "로그인",
    "login",
    "pwd",
)


def is_sensitive_window(window_title: str) -> bool:
    """윈도우 제목에 민감 정보 키워드가 포함되면 True를 반환한다."""
    lowered = (window_title or "").lower()
    return any(str(k).lower() in lowered for k in SENSITIVE_KEYWORDS)


class EventCollector:
    """이벤트를 수집하고 시간순으로 관리하는 컬렉터."""

    def __init__(self) -> None:
        self._events: List[Event] = []

    @property
    def events(self) -> List[Event]:
        """시간순으로 정렬된 이벤트 리스트를 반환한다."""
        return sorted(self._events, key=lambda e: e.timestamp)

    def add_mouse_click(
        self,
        t: float,
        x: int,
        y: int,
        button: str,
        window_title: str = "",
    ) -> Event:
        """마우스 클릭 이벤트를 추가한다."""
        ev = Event(
            timestamp=float(t),
            event_type="mouse_click",
            window_title=window_title,
            x=int(x),
            y=int(y),
            button=button,
            sensitive=is_sensitive_window(window_title),
        )
        self._events.append(ev)
        return ev

    def add_key(self, t: float, key: str, window_title: str = "") -> Event:
        """키 입력 이벤트를 추가한다. 민감 윈도우면 키를 마스킹한다."""
        sensitive = is_sensitive_window(window_title)
        masked_key = "***" if sensitive else str(key)
        ev = Event(
            timestamp=float(t),
            event_type="key",
            window_title=window_title,
            key=masked_key,
            sensitive=sensitive,
        )
        self._events.append(ev)
        return ev

    def add_window_focus(self, t: float, title: str = "") -> Event:
        """윈도우 포커스 이벤트를 추가한다. 민감 윈도우면 sensitive 플래그를 설정한다."""
        ev = Event(
            timestamp=float(t),
            event_type="window_focus",
            window_title=title,
            sensitive=is_sensitive_window(title),
        )
        self._events.append(ev)
        return ev

    def add_clipboard(
        self,
        t: float,
        action: str,
        length: int,
        window_title: str = "",
    ) -> Event:
        """클립보드 액션 이벤트를 추가한다."""
        ev = Event(
            timestamp=float(t),
            event_type="clipboard",
            window_title=window_title,
            action=action,
            length=int(length),
            sensitive=is_sensitive_window(window_title),
        )
        self._events.append(ev)
        return ev

    def to_jsonl(self, path) -> None:
        """이벤트를 JSONL 파일로 저장한다 (시간순 정렬)."""
        target = Path(path)
        if target.parent and str(target.parent) != "":
            target.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(e.to_dict(), ensure_ascii=False) for e in self.events]
        content = "\n".join(lines) + ("\n" if lines else "")
        target.write_text(content, encoding="utf-8")

    @staticmethod
    def load_jsonl(path) -> List[Event]:
        """JSONL 파일에서 이벤트를 로드하고 시간순으로 정렬해 반환한다."""
        target = Path(path)
        events: List[Event] = []
        if not target.exists():
            return events
        for line in target.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            try:
                events.append(Event.from_dict(json.loads(stripped)))
            except Exception:
                continue
        return sorted(events, key=lambda e: e.timestamp)
