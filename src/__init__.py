"""WORKFLOW VISION AI - MVP 파이프라인 패키지."""

__version__ = "0.1.0"

from .models import (
    AutomationSpec,
    Event,
    FrameObservation,
    GeneratedCode,
    PromptBundle,
    Question,
    SpecStep,
    TestReport,
)

__all__ = [
    "AutomationSpec",
    "Event",
    "FrameObservation",
    "GeneratedCode",
    "PromptBundle",
    "Question",
    "SpecStep",
    "TestReport",
]
