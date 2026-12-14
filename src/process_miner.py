"""WORKFLOW VISION AI MVP 파이프라인의 프로세스 마이닝 모듈."""

from typing import Any, Dict, List, Optional

from .models import Event, FrameObservation, SpecStep


class ProcessMiner:
    """이벤트/관찰을 업무 단계(SpecStep)로 변환하는 마이닝 모듈."""

    REPEAT_THRESHOLD: int = 3

    def __init__(self) -> None:
        self._counter: int = 0

    def mine(
        self,
        observations: List[FrameObservation],
        events: List[Event],
    ) -> List[SpecStep]:
        """관찰/이벤트를 단계 리스트로 변환한다.

        Args:
            observations: FrameObservation 리스트.
            events: Event 리스트.

        Returns:
            List[SpecStep]. 기본은 이벤트 기반 단계이며, 영상 관찰은 단계의
            보조 근거(video_context)로 합쳐진다. 마스킹된 프레임은 절대 단계가 되지 않는다.
        """
        steps: List[SpecStep] = []
        for g in self._group_consecutive(events or []):
            steps.append(self._build_step(g, source="event", index=len(steps) + 1))

        video_obs = [
            o
            for o in observations or []
            if o.source == "video"
            and not o.metadata.get("masked")
            and o.description
            and "[masked]" not in o.description
        ]

        if not steps:
            # 이벤트가 없을 때만 영상 관찰을 단계로 승격한다.
            for obs in video_obs:
                steps.append(
                    SpecStep(
                        step_id=f"step_{len(steps) + 1}",
                        action=obs.description,
                        source="video",
                        confidence=0.5,
                        repeat=1,
                        description=obs.description,
                        metadata=dict(obs.metadata),
                    )
                )
            return steps

        # 영상 관찰을 가장 가까운 이벤트 단계의 근거로 붙인다.
        for obs in video_obs:
            nearest = min(
                steps,
                key=lambda s: abs(float(s.metadata.get("timestamp", 0.0)) - obs.timestamp),
            )
            delta = abs(float(nearest.metadata.get("timestamp", 0.0)) - obs.timestamp)
            if delta > 1.0:
                continue
            context = nearest.metadata.setdefault("video_context", [])
            context.append(
                {
                    "timestamp": round(obs.timestamp, 2),
                    "description": obs.description,
                    "ocr_text": obs.metadata.get("ocr_text", ""),
                    "frame_path": obs.metadata.get("frame_path", ""),
                }
            )
            if obs.metadata.get("ocr_text"):
                nearest.confidence = min(1.0, nearest.confidence + 0.05)
        return steps

    def _group_consecutive(
        self,
        events: List[Event],
    ) -> List[Dict[str, Any]]:
        groups: List[Dict[str, Any]] = []
        for ev in sorted(events or [], key=lambda e: e.timestamp):
            key = self._action_key(ev)
            if key is None:
                continue
            if groups and groups[-1]["key"] == key:
                groups[-1]["count"] += 1
                groups[-1]["last"] = ev
            else:
                groups.append(
                    {
                        "key": key,
                        "action": self._action_label(key),
                        "count": 1,
                        "last": ev,
                    }
                )
        return groups

    @staticmethod
    def _action_key(ev: Event) -> Optional[str]:
        """이벤트를 식별 가능한 액션 키로 변환한다."""
        if ev.event_type == "mouse_click":
            return f"mouse_click:{ev.button or 'left'}"
        if ev.event_type == "key":
            return f"key:{ev.key}"
        if ev.event_type == "clipboard":
            return f"clipboard:{ev.action}"
        return None

    @staticmethod
    def _action_label(key: str) -> str:
        """액션 키를 읽기 쉬운 라벨로 변환한다."""
        kind, val = str(key).split(":", 1)
        if kind == "mouse_click":
            return f"Click {val}"
        if kind == "key":
            return f"Press key {val}"
        if kind == "clipboard":
            return f"Clipboard action {val}"
        return str(key)

    def _build_step(
        self,
        g: Dict[str, Any],
        source: str,
        index: int,
    ) -> SpecStep:
        last: Event = g["last"]
        repeat = int(g["count"]) if int(g["count"]) >= self.REPEAT_THRESHOLD else 1
        return SpecStep(
            step_id=f"step_{index}",
            action=g["action"],
            source=source,
            confidence=0.8 if source == "event" else 0.6,
            repeat=repeat,
            window_title=last.window_title,
            key=last.key,
            x=last.x,
            y=last.y,
            button=last.button,
            description=g["action"],
            metadata={
                "action_key": g["key"],
                "occurrences": int(g["count"]),
                "timestamp": float(last.timestamp),
            },
        )
