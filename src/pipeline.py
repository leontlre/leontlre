"""WORKFLOW VISION AI MVP 파이프라인 오케스트레이션 모듈."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .approval import ApprovalStore, code_id_for_files
from .business_analyst import BusinessAnalyst
from .code_generator import CodeGenerator
from .event_collector import EventCollector
from .llm_client import llm_status
from .models import AutomationSpec
from .ocr_agent import OCRAgent
from .process_miner import ProcessMiner
from .qa_agent import QAAgent
from .sandbox import SandboxRunner
from .prompt_builder import PromptBuilder
from .static_check import static_check
from .storage.db import Database
from .video_analyzer import VideoAnalyzer
from .vision_agent import VisionAgent


def run_pipeline(
    video_path: Optional[str] = None,
    events_path: Optional[str] = None,
    answers: Optional[Dict[str, Any]] = None,
    out_dir: str = "out",
    llm_client: Optional[Any] = None,
    enable_frames: bool = False,
    frames_dir: Optional[str] = None,
    llm_mode: str = "auto",
    max_attempts: int = 3,
    prefer_json: bool = False,
    ocr_agent: Optional[Any] = None,
    enable_ocr: bool = False,
    vision_agent: Optional[Any] = None,
    enable_vision: bool = False,
    db_path: Optional[str] = None,
    project_name: str = "workflow-vision-ai-mvp",
    qa_agent: Optional[Any] = None,
    enable_qa: bool = False,
    sandbox_runner: Optional[Any] = None,
    enable_sandbox: bool = False,
    approvals_path: Optional[str] = None,
) -> Dict[str, Any]:
    """WORKFLOW VISION AI MVP 전체 파이프라인을 실행한다.

    단계:
      1. 이벤트 로드 (EventCollector)
      2. 영상 관찰 (VideoAnalyzer)
      3. 프로세스 마이닝 (ProcessMiner)
      4. 비즈니스 분석가 검토 (BusinessAnalyst)
      5. 프롬프트 생성 (PromptBuilder)
      6. 코드 생성 (CodeGenerator)
      7. 정적 검사 (static_check)

    모든 단계에서 예외를 잡아 errors 리스트에 기록하고 계속 진행한다.

    Args:
        video_path: 영상 파일 경로 (선택).
        events_path: 이벤트 JSONL 파일 경로 (선택).
        answers: 비즈니스 분석가 질문에 대한 답변 딕셔너리 (선택).
        out_dir: 산출물 저장 디렉터리.
        llm_client: 주입 가능한 LLM 클라이언트 (선택).
        enable_frames: cv2로 실제 영상 프레임을 샘플링할지 여부.
        frames_dir: 추출 프레임 저장 디렉터리 (기본값: out/frames).
        llm_mode: LLM 모드 기록용 문자열(auto/stub/openai).
        max_attempts: 코드 생성 최대 재시도 횟수.
        prefer_json: LLM에 JSON 객체 응답을 요청할지 여부.
        ocr_agent: 주입 가능한 OCR 에이전트 (선택).
        enable_ocr: 주입이 없을 때 OCRAgent를 생성할지 여부.
        vision_agent: 주입 가능한 Vision 에이전트 (선택).
        enable_vision: 주입이 없을 때 VisionAgent를 생성할지 여부.
        db_path: SQLite DB 경로 (지정 시 파이프라인 결과 저장).
        project_name: DB 저장 시 프로젝트 이름.
        qa_agent: 주입 가능한 QA 에이전트.
        enable_qa: 주입이 없을 때 QAAgent를 생성할지 여부.
        sandbox_runner: 주입 가능한 샌드박스 실행기.
        enable_sandbox: 생성 코드를 격리 실행할지 여부(승인 게이트 적용).
        approvals_path: 승인 결정 JSONL 경로(샌드박스 게이트용).

    Returns:
        파이프라인 결과 dict.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    errors: List[str] = []
    result: Dict[str, Any] = {
        "status": "success",
        "errors": errors,
        "video_path": video_path or "",
        "events": [],
        "observations": [],
        "spec": None,
        "questions": [],
        "prompt_bundle": None,
        "generated_code": None,
        "test_report": None,
        "qa_report": None,
        "sandbox_result": None,
    }

    events = []
    try:
        if events_path:
            events = EventCollector.load_jsonl(events_path)
        result["events"] = [e.to_dict() for e in events]
    except Exception as exc:
        errors.append(f"events_stage_failed: {type(exc).__name__}: {exc}")

    if ocr_agent is None and enable_ocr:
        try:
            ocr_agent = OCRAgent()
        except Exception as exc:
            errors.append(f"ocr_agent_init_failed: {type(exc).__name__}: {exc}")

    if vision_agent is None and enable_vision:
        try:
            vision_agent = VisionAgent(
                mode="auto",
                client=llm_client if callable(getattr(llm_client, "chat_json", None)) else None,
            )
        except Exception as exc:
            errors.append(f"vision_agent_init_failed: {type(exc).__name__}: {exc}")

    observations = []
    analyzer = VideoAnalyzer(
        enable_frames=enable_frames,
        ocr_agent=ocr_agent,
        vision_agent=vision_agent,
    )
    try:
        frame_dir = frames_dir or str(out / "frames")
        observations = analyzer.analyze(video_path, events, frames_dir=frame_dir)
        result["observations"] = [o.to_dict() for o in observations]
    except Exception as exc:
        errors.append(f"video_analyzer_stage_failed: {type(exc).__name__}: {exc}")

    spec = None
    questions = []
    final_spec = None
    bundle = None
    generated = None
    report = None

    try:
        steps = ProcessMiner().mine(observations, events)
        spec = AutomationSpec(
            spec_id="spec_001",
            name="workflow-vision-ai-mvp",
            goal="사용자 업무 자동화",
            steps=steps,
        )
        result["spec"] = spec.to_dict()
    except Exception as exc:
        errors.append(f"process_miner_stage_failed: {type(exc).__name__}: {exc}")

    if spec is not None:
        try:
            updated_spec, questions = BusinessAnalyst().review(spec)
            result["questions"] = [q.to_dict() for q in questions]
            final_spec = BusinessAnalyst().apply_answers(updated_spec, answers)
        except Exception as exc:
            errors.append(f"business_analyst_stage_failed: {type(exc).__name__}: {exc}")
            final_spec = spec
    else:
        final_spec = spec

    if final_spec is not None:
        try:
            bundle = PromptBuilder().build(final_spec)
            result["prompt_bundle"] = bundle.to_dict()
        except Exception as exc:
            errors.append(f"prompt_builder_stage_failed: {type(exc).__name__}: {exc}")

    if qa_agent is None and enable_qa:
        qa_agent = QAAgent()

    generation_attempts = 0
    if bundle is not None:
        try:
            generated, report, generation_attempts = CodeGenerator(
                llm_client=llm_client
            ).generate_until_valid(
                bundle,
                final_spec,
                max_attempts=max_attempts,
                prefer_json=prefer_json,
                qa_agent=qa_agent,
            )
            result["generated_code"] = generated.to_dict()
        except Exception as exc:
            errors.append(f"code_generator_stage_failed: {type(exc).__name__}: {exc}")

    if generated is not None:
        try:
            report = static_check(generated)
            result["test_report"] = report.to_dict()
        except Exception as exc:
            errors.append(f"static_check_stage_failed: {type(exc).__name__}: {exc}")

    sandbox_result: Optional[Dict[str, Any]] = None
    qa_result: Optional[Dict[str, Any]] = None
    if generated is not None and enable_sandbox:
        try:
            if sandbox_runner is None:
                store = ApprovalStore(approvals_path) if approvals_path else None
                sandbox_runner = SandboxRunner(approval_store=store)
            code_id = code_id_for_files(generated.files)
            sandbox_result = sandbox_runner.run(generated, code_id, dry_run=True).to_dict()
            result["sandbox_result"] = sandbox_result
            report_dict = result.get("test_report") or {}
            report_dict["sandbox"] = sandbox_result
            result["test_report"] = report_dict
            if qa_agent is not None:
                qa_obj = qa_agent.review(generated, final_spec, sandbox_result)
                qa_result = qa_obj.to_dict()
                result["qa_report"] = qa_result
        except Exception as exc:
            errors.append(f"sandbox_stage_failed: {type(exc).__name__}: {exc}")
    elif generated is not None and qa_agent is not None:
        try:
            qa_obj = qa_agent.review(generated, final_spec)
            qa_result = qa_obj.to_dict()
            result["qa_report"] = qa_result
        except Exception as exc:
            errors.append(f"qa_stage_failed: {type(exc).__name__}: {exc}")

    try:
        if final_spec is not None:
            (out / "spec.yaml").write_text(
                json.dumps(final_spec.to_dict(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        (out / "observations.json").write_text(
            json.dumps(result["observations"], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if questions:
            (out / "questions.json").write_text(
                json.dumps([q.to_dict() for q in questions], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        if bundle is not None:
            (out / "prompts.json").write_text(
                json.dumps(bundle.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        if generated is not None:
            gen_dir = out / "generated"
            gen_dir.mkdir(parents=True, exist_ok=True)
            for fname, content in generated.files.items():
                (gen_dir / fname).write_text(content, encoding="utf-8")
        if report is not None:
            (out / "test_report.json").write_text(
                json.dumps(result["test_report"], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        if qa_result is not None:
            (out / "qa_report.json").write_text(
                json.dumps(qa_result, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        if sandbox_result is not None:
            (out / "sandbox_result.json").write_text(
                json.dumps(sandbox_result, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except Exception as exc:
        errors.append(f"artifact_save_failed: {type(exc).__name__}: {exc}")

    db_result: Optional[Dict[str, Any]] = None
    if db_path:
        try:
            with Database(db_path) as db:
                db_result = db.save_pipeline_result(
                    project_name=project_name,
                    result=result,
                    out_dir=out_dir,
                    answers=answers,
                )
        except Exception as exc:
            errors.append(f"db_save_failed: {type(exc).__name__}: {exc}")

    summary = {
        "status": "success" if not errors else "partial",
        "errors": errors,
        "events_count": len(events),
        "observations_count": len(observations),
        "frame_samples_saved": analyzer.frame_samples_saved,
        "frames_masked": analyzer.frames_masked,
        "llm_mode": llm_mode,
        "llm_status": llm_status(),
        "llm_client": (
            llm_client.name()
            if callable(getattr(llm_client, "name", None))
            else (type(llm_client).__name__ if llm_client is not None else "default-stub")
        ),
        "generation_attempts": generation_attempts,
        "prefer_json": bool(prefer_json),
        "ocr_status": (
            ocr_agent.status()
            if ocr_agent is not None and callable(getattr(ocr_agent, "status", None))
            else {"available": False}
        ),
        "vision_status": (
            vision_agent.status()
            if vision_agent is not None and callable(getattr(vision_agent, "status", None))
            else {"available": False}
        ),
        "steps_count": len(final_spec.steps) if final_spec is not None else 0,
        "questions_count": len(questions),
        "static_check_passed": bool(report.passed) if report is not None else None,
        "qa_passed": bool(qa_result["passed"]) if qa_result is not None else None,
        "step_coverage": float(qa_result["step_coverage"]) if qa_result is not None else None,
        "sandbox_status": sandbox_result.get("status") if sandbox_result is not None else None,
        "db_saved": db_result is not None,
        "db_result": db_result,
    }
    try:
        (out / "pipeline_summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        errors.append(f"pipeline_summary_save_failed: {type(exc).__name__}: {exc}")

    result["status"] = summary["status"]
    result["errors"] = errors
    result["steps_count"] = summary["steps_count"]
    result["questions_count"] = summary["questions_count"]
    result["static_check_passed"] = summary["static_check_passed"]
    result["llm_mode"] = summary["llm_mode"]
    result["frame_samples_saved"] = summary["frame_samples_saved"]
    result["frames_masked"] = summary["frames_masked"]
    result["generation_attempts"] = summary["generation_attempts"]
    result["db_saved"] = summary["db_saved"]
    result["db_result"] = summary["db_result"]
    result["qa_passed"] = summary["qa_passed"]
    result["step_coverage"] = summary["step_coverage"]
    result["sandbox_status"] = summary["sandbox_status"]
    return result
