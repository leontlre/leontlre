"""WORKFLOW VISION AI MVP 파이프라인의 비즈니스 분석가 모듈."""

from dataclasses import replace
from typing import Any, Dict, List, Optional, Tuple

from .models import AutomationSpec, Question


class BusinessAnalyst:
    """자동화 명세를 검토하고 누락된 비즈니스 정보를 질문으로 채운다."""

    def review(
        self,
        spec: AutomationSpec,
    ) -> Tuple[AutomationSpec, List[Question]]:
        """명세를 보강하고 확인이 필요한 질문 리스트를 생성한다.

        Args:
            spec: 검토 대상 자동화 명세.

        Returns:
            (보강된 명세, 질문 리스트).
        """
        updated = replace(spec)
        questions: List[Question] = []

        if not updated.input_path.strip():
            questions.append(
                Question(
                    id="q_input_path",
                    text="자동화 대상 입력 파일 경로를 알려주세요.",
                    priority="P0",
                    options=["C:/data/input.xlsx", "C:/data/in.xlsx"],
                    reason="입력 파일 경로가 확인되지 않아 자동화 코드를 생성할 수 없습니다.",
                )
            )

        if not updated.output_path.strip():
            questions.append(
                Question(
                    id="q_output_path",
                    text="자동화 결과 출력 파일 경로를 알려주세요.",
                    priority="P0",
                    options=["C:/data/output.xlsx", "C:/data/result.xlsx"],
                    reason="출력 파일 경로가 확인되지 않아 자동화 코드를 생성할 수 없습니다.",
                )
            )

        if updated.repeat_count is None or updated.repeat_count < 1:
            questions.append(
                Question(
                    id="q_repeat_count",
                    text="자동화가 반복 실행되어야 하는 횟수를 알려주세요.",
                    priority="P1",
                    options=["1", "3", "5", "10"],
                    reason="반복 횟수가 없어 단계 반복 처리를 설계할 수 없습니다.",
                )
            )

        if not updated.exception_handling.strip():
            questions.append(
                Question(
                    id="q_exception",
                    text="실행 중 예외 발생 시 처리 전략을 알려주세요.",
                    priority="P1",
                    options=["없음", "실패 시 재시도", "실패 시 알림"],
                    reason="예외 처리 규칙이 없어 안전한 자동화 코드를 생성할 수 없습니다.",
                )
            )

        return updated, questions

    def apply_answers(
        self,
        spec: AutomationSpec,
        answers: Dict[str, Any],
    ) -> AutomationSpec:
        """질문에 대한 답변을 명세에 반영한다.

        Args:
            spec: 답변을 반영할 원본 명세.
            answers: {question_id: answer} 형태의 답변 딕셔너리.

        Returns:
            답변이 반영된 명세.
        """
        updated = replace(spec)
        if not answers:
            return updated
        for qid, ans in answers.items():
            if ans is None:
                continue
            value = str(ans).strip()
            if not value:
                continue
            if qid == "q_input_path":
                updated.input_path = value
            elif qid == "q_output_path":
                updated.output_path = value
            elif qid == "q_repeat_count":
                try:
                    updated.repeat_count = int(float(value))
                except (ValueError, TypeError):
                    pass
            elif qid == "q_exception":
                updated.exception_handling = value
        return updated
