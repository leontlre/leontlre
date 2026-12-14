"""WORKFLOW VISION AI MVP 파이프라인의 데이터 모델 정의."""

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class Event:
    """사용자 또는 시스템이 발생시킨 단일 정황 이벤트."""

    timestamp: float
    event_type: str
    window_title: str = ""
    x: int = 0
    y: int = 0
    button: str = ""
    key: str = ""
    action: str = ""
    length: int = 0
    sensitive: bool = False

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "timestamp": self.timestamp,
            "event_type": self.event_type,
            "window_title": self.window_title,
            "x": self.x,
            "y": self.y,
            "button": self.button,
            "key": self.key,
            "action": self.action,
            "length": self.length,
            "sensitive": self.sensitive,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Event":
        """dict로부터 Event를 복원한다."""
        return cls(
            timestamp=float(d.get("timestamp") or 0.0),
            event_type=str(d.get("event_type") or "mouse_click"),
            window_title=str(d.get("window_title") or ""),
            x=int(d.get("x") or 0),
            y=int(d.get("y") or 0),
            button=str(d.get("button") or ""),
            key=str(d.get("key") or ""),
            action=str(d.get("action") or ""),
            length=int(d.get("length") or 0),
            sensitive=bool(d.get("sensitive") or False),
        )


@dataclass
class FrameObservation:
    """프레임/타임스탬프 단위의 관찰 결과."""

    timestamp: float
    frame_index: int = 0
    width: int = 0
    height: int = 0
    description: str = ""
    source: str = "event"
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "timestamp": self.timestamp,
            "frame_index": self.frame_index,
            "width": self.width,
            "height": self.height,
            "description": self.description,
            "source": self.source,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FrameObservation":
        """dict로부터 FrameObservation를 복원한다."""
        return cls(
            timestamp=float(d.get("timestamp") or 0.0),
            frame_index=int(d.get("frame_index") or 0),
            width=int(d.get("width") or 0),
            height=int(d.get("height") or 0),
            description=str(d.get("description") or ""),
            source=str(d.get("source") or "event"),
            metadata=dict(d.get("metadata") or {}),
        )


@dataclass
class SpecStep:
    """자동화 명세의 개별 단계."""

    step_id: str
    action: str
    source: str = "event"
    confidence: float = 0.5
    repeat: int = 1
    window_title: str = ""
    key: str = ""
    x: int = 0
    y: int = 0
    button: str = ""
    description: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "step_id": self.step_id,
            "action": self.action,
            "source": self.source,
            "confidence": self.confidence,
            "repeat": self.repeat,
            "window_title": self.window_title,
            "key": self.key,
            "x": self.x,
            "y": self.y,
            "button": self.button,
            "description": self.description,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SpecStep":
        """dict로부터 SpecStep를 복원한다."""
        return cls(
            step_id=str(d.get("step_id") or "step_unknown"),
            action=str(d.get("action") or ""),
            source=str(d.get("source") or "event"),
            confidence=float(d.get("confidence") or 0.5),
            repeat=int(d.get("repeat") or 1),
            window_title=str(d.get("window_title") or ""),
            key=str(d.get("key") or ""),
            x=int(d.get("x") or 0),
            y=int(d.get("y") or 0),
            button=str(d.get("button") or ""),
            description=str(d.get("description") or ""),
            metadata=dict(d.get("metadata") or {}),
        )


@dataclass
class AutomationSpec:
    """전체 자동화 명세."""

    spec_id: str
    name: str
    goal: str = ""
    steps: List[SpecStep] = field(default_factory=list)
    input_path: str = ""
    output_path: str = ""
    repeat_count: int = 1
    exception_handling: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "spec_id": self.spec_id,
            "name": self.name,
            "goal": self.goal,
            "steps": [s.to_dict() for s in self.steps],
            "input_path": self.input_path,
            "output_path": self.output_path,
            "repeat_count": self.repeat_count,
            "exception_handling": self.exception_handling,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AutomationSpec":
        """dict로부터 AutomationSpec를 복원한다."""
        return cls(
            spec_id=str(d.get("spec_id") or "spec_unknown"),
            name=str(d.get("name") or "unnamed"),
            goal=str(d.get("goal") or ""),
            steps=[SpecStep.from_dict(s) for s in (d.get("steps") or [])],
            input_path=str(d.get("input_path") or ""),
            output_path=str(d.get("output_path") or ""),
            repeat_count=int(d.get("repeat_count") or 1),
            exception_handling=str(d.get("exception_handling") or ""),
            metadata=dict(d.get("metadata") or {}),
        )


@dataclass
class Question:
    """비즈니스 분석가가 생성한 사전 질문."""

    id: str
    text: str
    priority: str = "P2"
    options: List[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "id": self.id,
            "text": self.text,
            "priority": self.priority,
            "options": list(self.options),
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Question":
        """dict로부터 Question를 복원한다."""
        return cls(
            id=str(d.get("id") or "q_unknown"),
            text=str(d.get("text") or ""),
            priority=str(d.get("priority") or "P2"),
            options=list(d.get("options") or []),
            reason=str(d.get("reason") or ""),
        )


@dataclass
class PromptBundle:
    """바이브 코딩용 프롬프트 번들."""

    system_prompt: str
    user_prompt: str
    checklist: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "system_prompt": self.system_prompt,
            "user_prompt": self.user_prompt,
            "checklist": list(self.checklist),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PromptBundle":
        """dict로부터 PromptBundle를 복원한다."""
        return cls(
            system_prompt=str(d.get("system_prompt") or ""),
            user_prompt=str(d.get("user_prompt") or ""),
            checklist=list(d.get("checklist") or []),
        )


@dataclass
class GeneratedCode:
    """생성된 자동화 코드 파일 모음."""

    files: Dict[str, str] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "files": {str(k): str(v) for k, v in self.files.items()},
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "GeneratedCode":
        """dict로부터 GeneratedCode를 복원한다."""
        raw = d.get("files") or {}
        files: Dict[str, str] = {}
        if isinstance(raw, dict):
            files = {str(k): str(v) for k, v in raw.items()}
        return cls(files=files, metadata=dict(d.get("metadata") or {}))


@dataclass
class TestReport:
    """정적 검사 결과."""

    passed: bool = True
    checks: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """JSON 직렬화 가능한 dict로 변환한다."""
        return {
            "passed": self.passed,
            "checks": [dict(c) for c in self.checks],
            "errors": list(self.errors),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "TestReport":
        """dict로부터 TestReport를 복원한다."""
        return cls(
            passed=bool(d.get("passed", True)),
            checks=list(d.get("checks") or []),
            errors=list(d.get("errors") or []),
        )
