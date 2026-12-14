"""WORKFLOW VISION AI MVP 파이프라인 CLI."""

import argparse
import json
from pathlib import Path
from typing import List, Optional

from .llm_client import create_llm_client
from .pipeline import run_pipeline
from .samples.make_sample import SAMPLE_EVENTS_FILENAME, write_sample_events


def build_parser() -> argparse.ArgumentParser:
    """CLI argparse 파서를 생성한다."""
    parser = argparse.ArgumentParser(
        prog="src",
        description="WORKFLOW VISION AI MVP 파이프라인",
    )
    parser.add_argument(
        "--events",
        type=str,
        default=None,
        help="이벤트 JSONL 파일 경로",
    )
    parser.add_argument(
        "--video",
        type=str,
        default=None,
        help="영상 파일 경로",
    )
    parser.add_argument(
        "--answers",
        type=str,
        default=None,
        help="비즈니스 분석가 질문 답변 JSON 파일 경로",
    )
    parser.add_argument(
        "--out",
        type=str,
        default="out",
        help="산출물 저장 디렉터리 (기본값: out)",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="샘플 이벤트 자동 생성 후 파이프라인 실행",
    )
    parser.add_argument(
        "--llm",
        choices=("auto", "stub", "openai"),
        default="auto",
        help="LLM 모드 (기본 auto: 키가 있으면 실제 API, 없으면 스텁)",
    )
    parser.add_argument(
        "--frames",
        action="store_true",
        help="cv2로 실제 영상 프레임을 샘플링해 관찰에 추가 (--video 필요)",
    )
    parser.add_argument(
        "--frames-dir",
        type=str,
        default=None,
        help="추출 프레임 저장 디렉터리 (기본값: <out>/frames)",
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=3,
        help="정적 검사 실패 시 코드 재생성 최대 횟수 (기본 3)",
    )
    parser.add_argument(
        "--json-mode",
        action="store_true",
        help="LLM에 JSON 객체 응답을 요청 (모델이 미지원 시 자동 폴백)",
    )
    parser.add_argument(
        "--ocr",
        action="store_true",
        help="OCRAgent로 프레임 텍스트/UI 요소 인식 (Tesseract 엔진 필요)",
    )
    parser.add_argument(
        "--vision",
        action="store_true",
        help="VisionAgent로 프레임 행동 라벨 추출 (API 클라이언트 없으면 규칙 기반)",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=None,
        help="SQLite DB 경로 (지정 시 결과를 13개 테이블에 저장)",
    )
    parser.add_argument(
        "--project-name",
        type=str,
        default="workflow-vision-ai-mvp",
        help="DB 저장 시 프로젝트 이름",
    )
    parser.add_argument(
        "--qa",
        action="store_true",
        help="QA 에이전트로 단계 커버리지·안전성 검증",
    )
    parser.add_argument(
        "--sandbox",
        action="store_true",
        help="생성 코드를 임시 디렉터리에서 dry-run 실행(승인 게이트 적용)",
    )
    parser.add_argument(
        "--approvals",
        type=str,
        default=None,
        help="승인 결정 JSONL 경로 (예: out/approvals/decisions.jsonl)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI 진입점."""
    parser = build_parser()
    args = parser.parse_args(argv)

    events_path = args.events
    if args.sample:
        sample_file = Path(args.out) / SAMPLE_EVENTS_FILENAME
        sample_file.parent.mkdir(parents=True, exist_ok=True)
        write_sample_events(str(sample_file))
        events_path = str(sample_file)

    answers = None
    if args.answers:
        answers = json.loads(Path(args.answers).read_text(encoding="utf-8"))

    try:
        llm_client = create_llm_client(args.llm)
    except Exception as exc:  # 키 누락 등 → 스텁으로 폴백하고 이유를 출력
        print(f"[warn] LLM 클라이언트 생성 실패, stub 사용: {type(exc).__name__}: {exc}")
        llm_client = create_llm_client("stub")

    summary = run_pipeline(
        video_path=args.video,
        events_path=events_path,
        answers=answers,
        out_dir=args.out,
        llm_client=llm_client,
        enable_frames=args.frames,
        frames_dir=args.frames_dir,
        llm_mode=args.llm,
        max_attempts=args.max_attempts,
        prefer_json=args.json_mode,
        enable_ocr=args.ocr,
        enable_vision=args.vision,
        db_path=args.db,
        project_name=args.project_name,
        enable_qa=args.qa,
        enable_sandbox=args.sandbox,
        approvals_path=args.approvals,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
