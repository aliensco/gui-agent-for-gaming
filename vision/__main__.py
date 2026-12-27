"""B 岗离线工具。只处理本地内容区截图，不访问模型、不控制桌面。"""

import argparse
import json
from pathlib import Path

from .evidence import draw_ranges, fixture_feedback, inspect_one, review
from .fixtures import generate
from .images import read_image, save_image
from .perception import BattleVision


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="生成独立标定图和合成留出集，并运行完整复核")
    demo.add_argument("--out", type=Path, required=True, help="使用新目录，防止覆盖旧证据")
    for cmd, help_text in (
        ("review", "对标注留出集评测"),
        ("inspect", "识别单张图"),
        ("range", "生成四方向范围叠图"),
    ):
        sub = commands.add_parser(cmd, help=help_text)
        sub.add_argument("--profile", type=Path, required=True)
        sub.add_argument("--out", type=Path, required=True, help="输出到新目录")
        if cmd == "review":
            sub.add_argument("--labels", type=Path, required=True)
        else:
            sub.add_argument("--image", type=Path, required=True)
            sub.add_argument(
                "--view",
                choices=("unknown", "battle", "drag", "direction", "settlement"),
                default="unknown",
            )
            if cmd == "range":
                sub.add_argument("--operator", required=True)
                sub.add_argument("--tile", type=int, nargs=2, required=True, metavar=("COL", "ROW"))
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error(f"输出目录已存在，请指定新目录 {args.out}")
    if args.command == "demo":
        generate(args.out)
        vision = BattleVision(args.out / "profile.json")
        result = review(vision, args.out / "labels.json", args.out / "evidence")
        result["synthetic_feedback"] = fixture_feedback(vision, args.out)
    else:
        vision = BattleVision(args.profile)
        if args.command == "review":
            result = review(vision, args.labels, args.out)
        else:
            folder, image = args.image.parent, args.image.name
            state, detail = inspect_one(vision, folder, image, args.view, args.out)
            result = dict(state=state, diagnostics=detail)
            if args.command == "range":
                if not state["calib_id"] or args.operator not in vision.config["operators"]:
                    parser.error("请核实当前视角、标定、格位及干员")
                output = draw_ranges(
                    vision, read_image(folder, image), detail["view"], args.tile, args.operator
                )
                save_image(args.out / "ranges.png", output)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"输出目录 {args.out.resolve()}")
    return 1 if result.get("passed") is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
