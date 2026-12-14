"""WORKFLOW VISION AI MVP 파이프라인용 샘플 이벤트 생성기."""

import json
from pathlib import Path
from typing import List, Optional

from ..event_collector import EventCollector
from ..models import Event

SAMPLE_EVENTS_FILENAME = "sample_events.jsonl"


def generate_sample_events(collector: Optional[EventCollector] = None) -> List[Event]:
    """'엑셀 열기 -> 데이터 복사 -> 웹사이트 로그인 -> 검색 -> 데이터 입력 -> 저장' 시나리오의 샘플 이벤트를 생성한다.

    Args:
        collector: 이벤트를 추가할 EventCollector (없으면 새로 생성).

    Returns:
        시간순으로 정렬된 Event 리스트.
    """
    c = collector if collector is not None else EventCollector()
    c.add_window_focus(0.0, "상품관리.xlsx - Excel")
    c.add_mouse_click(1.2, 140, 90, "left", "상품관리.xlsx - Excel")
    c.add_clipboard(2.6, "copy", 1536, "상품관리.xlsx - Excel")
    c.add_window_focus(4.0, "네이버 - 로그인")
    c.add_key(5.0, "a", "네이버 - 로그인")
    c.add_key(5.3, "b", "네이버 - 로그인")
    c.add_key(5.6, "c", "네이버 - 로그인")
    c.add_window_focus(7.0, "네이버 - 검색")
    c.add_mouse_click(8.2, 320, 210, "left", "네이버 - 검색")
    c.add_key(9.0, "Enter", "네이버 - 검색")
    c.add_window_focus(11.0, "크롬 - 엑셀")
    c.add_mouse_click(12.5, 90, 70, "left", "크롬 - 엑셀")
    c.add_clipboard(14.0, "paste", 1536, "크롬 - 엑셀")
    c.add_mouse_click(15.5, 230, 160, "left", "크롬 - 엑셀")
    c.add_key(17.0, "Ctrl+S", "크롬 - 엑셀")
    return c.events


def write_sample_events(path, events: Optional[List[Event]] = None) -> Path:
    """샘플 이벤트를 JSONL 파일로 기록한다.

    Args:
        path: 출력 파일 경로.
        events: 직접 지정할 이벤트 리스트 (None이면 샘플 시나리오 생성).

    Returns:
        저장된 파일 경로.
    """
    c = EventCollector()
    if events is None:
        generate_sample_events(c)
    else:
        for ev in events:
            if ev.event_type == "mouse_click":
                c.add_mouse_click(ev.timestamp, ev.x, ev.y, ev.button, ev.window_title)
            elif ev.event_type == "key":
                c.add_key(ev.timestamp, ev.key, ev.window_title)
            elif ev.event_type == "window_focus":
                c.add_window_focus(ev.timestamp, ev.window_title)
            elif ev.event_type == "clipboard":
                c.add_clipboard(ev.timestamp, ev.action, ev.length, ev.window_title)
    c.to_jsonl(path)
    return Path(path)
