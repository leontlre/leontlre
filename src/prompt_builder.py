"""WORKFLOW VISION AI MVP 파이프라인의 프롬프트 빌더 모듈."""

from typing import List

from .models import AutomationSpec, PromptBundle


class PromptBuilder:
    """자동화 명세를 바이브 코딩 프롬프트로 변환하는 빌더."""

    SAFETY_RULES: List[str] = [
        "사용자 승인 게이트: 자동화 코드 실행은 반드시 사용자 승인 후에만 수행한다.",
        "드라이런 모드: 기본 실행 모드는 --dry-run 으로 먼저 검증한다.",
        "타임아웃: 실행에는 반드시 타임아웃이 설정되어야 한다.",
        "최소권한: 자동화는 필요 최소한의 권한으로 수행한다.",
        "로그: 모든 자동화 동작은 로그로 남긴다.",
    ]

    CHECKLIST: List[str] = [
        "사용자 승인 게이트 --approve 가 포함되어 있는가?",
        "--dry-run 실행 모드가 포함되어 있는가?",
        "실행 타임아웃이 설정되어 있는가?",
        "최소 권한 원칙이 지켜지는가?",
        "동작 로그가 남는가?",
    ]

    def build(self, spec: AutomationSpec) -> PromptBundle:
        """명세를 안전 규칙이 포함된 프롬프트 번들로 변환한다.

        Args:
            spec: 자동화 명세.

        Returns:
            system_prompt, user_prompt, checklist 를 담은 PromptBundle.
        """
        system_prompt = "당신은 WORKFLOW VISION AI 자동화 코드 생성 전문가입니다.\n"
        system_prompt += "아래 안전 규칙을 모든 생성 코드에 반드시 반영하세요.\n"
        system_prompt += "\n".join(f"- {r}" for r in self.SAFETY_RULES)
        user_prompt = self._format_spec(spec)
        checklist = list(self.CHECKLIST)
        return PromptBundle(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            checklist=checklist,
        )

    def _format_spec(self, spec: AutomationSpec) -> str:
        """명세를 LLM이 바로 사용할 수 있는 YAML 형태 문자열로 변환한다."""
        lines = [
            "# WORKFLOW VISION AI 자동화 명세",
            f"spec_id: {spec.spec_id}",
            f"name: {spec.name}",
            f"goal: {spec.goal}",
            f"input_path: {spec.input_path}",
            f"output_path: {spec.output_path}",
            f"repeat_count: {spec.repeat_count}",
            f"exception_handling: {spec.exception_handling}",
            "steps:",
        ]
        if not spec.steps:
            lines.append("  []")
        for s in spec.steps:
            lines.append(f"  - step_id: {s.step_id}")
            lines.append(f"    action: {s.action}")
            lines.append(f"    source: {s.source}")
            lines.append(f"    confidence: {s.confidence}")
            lines.append(f"    repeat: {s.repeat}")
            lines.append(f"    window_title: {s.window_title}")
            lines.append(f"    key: {s.key}")
            lines.append(f"    button: {s.button}")
            lines.append(f"    x: {s.x}")
            lines.append(f"    y: {s.y}")
            lines.append(f"    description: {s.description}")
        lines.append("")
        lines.append("위 명세를 실행 가능한 자동화 코드로 작성해 주세요. 안전 규칙을 반드시 지켜 주세요.")
        return "\n".join(lines)
