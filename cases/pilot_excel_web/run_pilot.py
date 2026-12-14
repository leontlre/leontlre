"""T8 파일럿 실행기.

    python -m cases.pilot_excel_web.run_pilot [--out <dir>]

파이프라인 전체(이벤트 → 명세 → 프롬프트 → 코드 → QA → 샌드박스 → 승인 → DB)를
한 번에 돌리고 골드셋 대비 커버리지를 pilot_report.json으로 저장한다.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.approval import ApprovalStore, build_request  # noqa: E402
from src.pipeline import run_pipeline  # noqa: E402
from src.samples.make_sample import write_sample_events  # noqa: E402
from src.storage.db import Database  # noqa: E402

CASE_DIR = Path(__file__).resolve().parent
MIN_COVERAGE = 0.7


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run(out_dir: Optional[str] = None, events_path: Optional[str] = None) -> Dict[str, Any]:
    """파일럿을 실행하고 보고서 dict를 반환한다."""
    out = Path(out_dir) if out_dir else CASE_DIR / "out"
    out.mkdir(parents=True, exist_ok=True)
    events = Path(events_path) if events_path else out / "events.jsonl"
    write_sample_events(str(events))

    answers = _load_json(CASE_DIR / "answers.json")
    gold = _load_json(CASE_DIR / "gold_set.json")
    decisions_path = str(out / "approvals" / "decisions.jsonl")
    common = dict(
        video_path=None,
        events_path=str(events),
        answers=answers,
        out_dir=str(out),
        enable_qa=True,
    )

    # 1단계: 코드 생성 + 승인 요청 (샌드박스 미실행)
    run_pipeline(**common)

    # 승인 시뮬레이션: 사용자가 diff를 검토하고 영구 승인한 것으로 기록
    approval_request = build_request(str(out))
    ApprovalStore(decisions_path).decide(
        approval_request.code_id,
        "permanent",
        decided_by="pilot_user",
        reason="파일럿 검토 후 승인",
    )

    # 2단계: 승인된 코드로 샌드박스 dry-run + DB 저장까지 통합 실행
    summary = run_pipeline(
        **common,
        enable_sandbox=True,
        approvals_path=decisions_path,
        db_path=str(out / "pilot.db"),
        project_name="pilot_excel_web",
    )

    actual_steps = [
        str(s.get("action", "")) for s in (summary.get("spec") or {}).get("steps", [])
    ]
    remaining = list(actual_steps)
    matched: List[str] = []
    for expected in gold["steps"]:
        if expected in remaining:
            remaining.remove(expected)
            matched.append(expected)
    coverage = len(matched) / max(1, len(gold["steps"]))

    qa_report = summary.get("qa_report") or {}
    p0_issues = [
        i for i in qa_report.get("issues", []) if i.get("severity") == "P0"
    ]
    with Database(str(out / "pilot.db")) as db:
        chain_ok = db.audit_chain_valid()
        counts = db.counts()

    checks = {
        "pipeline_success": summary.get("status") == "success",
        "step_coverage": coverage >= MIN_COVERAGE,
        "static_check": bool(summary.get("static_check_passed")),
        "qa_no_p0": not p0_issues,
        "sandbox_pass": summary.get("sandbox_status") == "pass",
        "audit_chain": chain_ok,
    }
    passed = all(checks.values())

    report = {
        "case": "pilot_excel_web",
        "passed": passed,
        "checks": checks,
        "gold_steps": gold["steps"],
        "actual_steps": actual_steps,
        "matched_steps": matched,
        "coverage": round(coverage, 3),
        "generation_attempts": summary.get("generation_attempts"),
        "qa_step_coverage": qa_report.get("step_coverage"),
        "sandbox_status": summary.get("sandbox_status"),
        "approval_status": "diff 검토 후 영구 승인 → 샌드박스 dry-run 허용",
        "code_id": approval_request.code_id,
        "risk_flags": approval_request.risk_flags,
        "db_counts": counts,
        "errors": summary.get("errors", []),
        "pipeline_summary": {
            k: summary.get(k)
            for k in (
                "status",
                "events_count",
                "steps_count",
                "questions_count",
                "static_check_passed",
                "llm_client",
                "ocr_status",
                "vision_status",
            )
        },
    }
    (out / "pilot_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="pilot", description="엑셀→웹 파일럿 실행")
    parser.add_argument("--out", type=str, default=None, help="출력 디렉터리")
    parser.add_argument("--events", type=str, default=None, help="이벤트 JSONL 경로")
    args = parser.parse_args(argv)
    report = run(args.out, args.events)
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
