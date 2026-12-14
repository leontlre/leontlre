"""T4 녹화 CLI.

    python -m src.record --seconds 10 --out demo

사용자 동의 없이 녹화하지 마세요. 수집된 영상/이벤트는 로컬에만 저장됩니다.
"""

import argparse
import json
from pathlib import Path
from typing import List, Optional

from .recorder import DesktopRecorder


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="src.record", description="PC 업무 녹화 및 이벤트 수집")
    parser.add_argument("--out", type=str, default="out", help="저장 디렉터리")
    parser.add_argument("--name", type=str, default="session", help="파일 기본 이름")
    parser.add_argument("--seconds", type=float, default=10.0, help="녹화 시간(초)")
    parser.add_argument("--fps", type=int, default=10, help="초당 프레임 수")
    parser.add_argument(
        "--exclude",
        type=str,
        default="",
        help="제외 영역 'x,y,w,h;x,y,w,h' 형식 (예: 0,0,300,200)",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="녹화 시작을 확인했습니다 (필수)",
    )
    return parser


def parse_regions(raw: str) -> List[List[int]]:
    """'x,y,w,h;...' 문자열을 영역 리스트로 변환한다."""
    regions: List[List[int]] = []
    for part in (raw or "").split(";"):
        if not part.strip():
            continue
        try:
            values = [int(v.strip()) for v in part.split(",")]
        except ValueError:
            continue
        if len(values) == 4:
            regions.append(values)
    return regions


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.confirm:
        print("녹화를 시작하려면 --confirm 옵션을 명시해야 합니다.")
        return 2

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    video = out / f"{args.name}.avi"
    recorder = DesktopRecorder(fps=args.fps, exclude_regions=parse_regions(args.exclude))
    summary = recorder.record(str(video), args.seconds)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if not summary["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
