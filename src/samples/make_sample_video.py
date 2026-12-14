"""CLI `--frames` 검증용 합성 영상 생성기.

실제 녹화 파일이 없어도 프레임 샘플링/민감 마스킹을 시험할 수 있도록
샘플 이벤트(엑셀 → 로그인 → 검색 → 저장)와 시간축이 맞는 영상을 만든다.
외부 의존성은 cv2(optional)만 사용한다.
"""

import argparse
from pathlib import Path
from typing import List, Optional

import numpy as np

SAMPLE_VIDEO_FILENAME = "sample_work.avi"
FPS = 10
DURATION_SEC = 18


def _windows() -> List[tuple]:
    """(시작초, 끝초, 제목, 색) 형태의 화면 구간."""
    return [
        (0.0, 3.5, "Excel - 상품관리", (35, 70, 45)),
        (3.5, 6.5, "Firefox - 로그인", (70, 35, 45)),
        (6.5, 10.5, "Firefox - 검색", (45, 45, 80)),
        (10.5, 18.0, "Chrome - 엑셀", (80, 70, 35)),
    ]


def write_sample_video(path: str, fps: int = FPS, duration: int = DURATION_SEC) -> bool:
    """합성 영상을 저장한다. cv2가 없으면 False를 반환한다."""
    try:
        import cv2
    except Exception:
        return False

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(
        str(target), cv2.VideoWriter_fourcc(*"MJPG"), fps, (640, 360)
    )
    if not writer.isOpened():
        return False

    windows = _windows()
    try:
        for i in range(fps * duration):
            t = i / fps
            title, color = next(
                ((w[2], w[3]) for w in windows if w[0] <= t < w[1]),
                ("Desktop", (30, 30, 30)),
            )
            frame = np.full((360, 640, 3), color, dtype=np.uint8)
            # 움직이는 커서/강조 영역 → 프레임 차이를 만들어 샘플링 검증에 사용
            x = 40 + (i * 12) % 520
            cv2.rectangle(frame, (x, 120), (x + 90, 210), (220, 220, 220), -1)
            cv2.putText(
                frame,
                title,
                (30, 40),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.8,
                (255, 255, 255),
                2,
            )
            writer.write(frame)
    finally:
        writer.release()
    return True


def main(argv: Optional[List[str]] = None) -> int:
    """CLI 진입점."""
    parser = argparse.ArgumentParser(description="샘플 합성 영상 생성")
    parser.add_argument("--out", type=str, default="out", help="저장 디렉터리")
    args = parser.parse_args(argv)
    path = str(Path(args.out) / SAMPLE_VIDEO_FILENAME)
    ok = write_sample_video(path)
    print(path if ok else "cv2가 없어 영상을 생성하지 못했습니다.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
