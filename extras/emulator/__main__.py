import argparse
from pathlib import Path

from .adapter import Emulator, record, review, write


def main():
    parser = argparse.ArgumentParser(description="本机模拟器只读采集与手工部署回看")
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    sub = parser.add_subparsers(dest="mode", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("--serial", required=True)
    cap.add_argument("--package", required=True)
    cap.add_argument("--size", type=int, nargs=2, required=True)
    cap.add_argument("--region", type=int, nargs=4, required=True)
    cap.add_argument("--mask", type=int, nargs=4, action="append", default=[])
    cap.add_argument("--count", type=int, default=1)
    cap.add_argument("--interval-ms", type=int, default=200)
    rev = sub.add_parser("review")
    rev.add_argument("--frames", type=int, nargs=4, required=True)
    rev.add_argument("--operator", required=True)
    rev.add_argument("--tile", type=int, nargs=2, required=True)
    rev.add_argument("--direction", choices=("up", "down", "left", "right"), required=True)
    rev.add_argument("--distance", type=int, required=True)
    args = parser.parse_args()
    if args.mode == "capture":
        print(
            record(
                Emulator(args.serial, args.package),
                args.profile,
                args.folder,
                args.size,
                args.region,
                args.mask,
                args.count,
                args.interval_ms,
            )
        )
    else:
        result = review(
            args.profile,
            args.folder,
            args.frames,
            args.operator,
            args.tile,
            args.direction,
            args.distance,
        )
        dest = args.folder / f"review-{args.frames[0]:04d}.json"
        write(dest, result)
        print(dest, result["receipt"]["status"])


if __name__ == "__main__":
    main()
