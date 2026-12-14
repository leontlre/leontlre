"""T5 승인 CLI.

    python -m src.approve --out out --create
    python -m src.approve --out out --serve --port 8765
    python -m src.approve --out out --approve <code_id> --scope once --reason "확인"
    python -m src.approve --out out --check <code_id>
"""

import argparse
import json
from pathlib import Path
from typing import List, Optional

from .approval import (
    ApprovalGate,
    ApprovalRequired,
    ApprovalServer,
    ApprovalStore,
    build_request,
    code_id_for_files,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="src.approve", description="자동화 코드 승인 게이트")
    parser.add_argument("--out", type=str, default="out", help="파이프라인 산출물 디렉터리")
    parser.add_argument("--create", action="store_true", help="승인 요청 생성")
    parser.add_argument("--serve", action="store_true", help="로컬 승인 UI 서버 실행")
    parser.add_argument("--port", type=int, default=8765, help="서버 포트(기본 8765)")
    parser.add_argument("--approve", type=str, default=None, help="승인할 code_id")
    parser.add_argument("--reject", type=str, default=None, help="거부할 code_id")
    parser.add_argument("--scope", type=str, default="once", choices=("once", "conditional", "permanent"))
    parser.add_argument("--reason", type=str, default="")
    parser.add_argument("--by", type=str, default="user")
    parser.add_argument("--check", type=str, default=None, help="승인 상태 확인할 code_id")
    return parser


def _store(out_dir: str) -> ApprovalStore:
    return ApprovalStore(str(Path(out_dir) / "approvals" / "decisions.jsonl"))


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    out_dir = str(Path(args.out))
    store = _store(out_dir)

    if args.create:
        request = build_request(out_dir)
        summary = {
            "code_id": request.code_id,
            "files": sorted(request.files),
            "risk_flags": request.risk_flags,
            "test_passed": request.test_passed,
            "request_path": str(Path(out_dir) / "approvals" / "requests" / f"{request.code_id}.json"),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.approve or args.reject:
        code_id = args.approve or args.reject
        decision = store.decide(
            code_id,
            args.scope,
            approved=bool(args.approve),
            decided_by=args.by,
            reason=args.reason,
        )
        print(json.dumps(decision.to_dict(), ensure_ascii=False, indent=2))
        return 0

    if args.check:
        gate = ApprovalGate(store)
        try:
            allowed, reason = gate.check(args.check, consume=False)
            print(json.dumps({"allowed": allowed, "reason": reason}, ensure_ascii=False))
            return 0 if allowed else 3
        except ApprovalRequired as exc:
            print(json.dumps({"allowed": False, "reason": str(exc)}, ensure_ascii=False))
            return 3

    if args.serve:
        ApprovalServer(store, args.port).serve_forever()
        return 0

    build_parser().print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
