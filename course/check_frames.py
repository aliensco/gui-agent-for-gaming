"""Verify independent screenshot volumes against the tracked index (Python 3.11+)."""

import argparse
import csv
import hashlib
import re
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def index():
    with (HERE / "frames-index.csv").open(encoding="utf-8", newline="") as fp:
        rows = list(csv.DictReader(fp))
    packages = {row["filename"]: row for row in rows}
    slots = [(r["study"], s) for r in rows for s in r["slots"].split("|")]
    require(len(rows) == len(packages) == 36, "分包索引数量有误")
    require(len(slots) == len(set(slots)) == 80, "局号重复或缺失")
    require(sum(int(r["images"]) for r in rows) == 4852, "原图总数不符")
    return packages


def verify(path, meta):
    require(path.stat().st_size == int(meta["bytes"]), f"长度不一致 {path.name}")
    with path.open("rb") as fp:
        require(digest(fp) == meta["sha256"], f"压缩包摘要不符 {path.name}")
    with ZipFile(path) as archive:
        manifest = f"course/frames/{path.stem}.sha256"
        files = set(archive.namelist())
        require(len(files) == len(archive.infolist()), "重复文件名")
        files.remove(manifest)
        require(len(files) == int(meta["images"]), "原图数不一致")
        slots = set()
        for line in archive.read(manifest).decode("utf-8-sig").splitlines():
            expected, name = line.split(maxsplit=1)
            parts = PurePosixPath(name).parts
            require(len(parts) == 5 and parts[:3] == ("runs", meta["study"], "runs"), name)
            require(re.fullmatch(r"[\w-]+\.png", parts[4]), name)
            slots.add(parts[3])
            files.remove(name)
            with archive.open(name) as src:
                require(digest(src) == expected, name)
        require(not files and slots == set(meta["slots"].split("|")), "分包内的局号或目录不符")
    return int(meta["images"])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path, help="存放一个或多个 frames-*.zip 的目录")
    cli.add_argument("--all", action="store_true", help="要求 36 个分包齐全")
    args = cli.parse_args()
    packages = index()
    paths = sorted(args.folder.glob("frames-*.zip"))
    require(paths, "未找到分包")
    n = 0
    for path in paths:
        require(path.name in packages, f"未知分包 {path.name}")
        n += verify(path, packages[path.name])
    require(not args.all or len(paths) == len(packages), "分包不全")
    print(f"核验通过，共 {len(paths)}/{len(packages)} 包，{n}/4852 张脱敏图。")


if __name__ == "__main__":
    main()
