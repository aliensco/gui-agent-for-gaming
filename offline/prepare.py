"""Fetch pinned input trees in a private workspace. No npm scripts or game client."""

from pathlib import Path
from subprocess import check_output, run

ROOT = Path(__file__).resolve().parent / "local"
PINS = {
    "aue": ("ArknightsDevs/Arknights-Universal-Engine", "95da3811552bcdc798942f862c5428fc09d9e567"),
    "game": ("Kengxxiao/ArknightsGameData", "947d8064edd40d0b0174d6cb87525d5153944d84"),
    "maa": (
        "MaaAssistantArknights/MaaAssistantArknights",
        "723f303f55a781c29f78682345e08a1f5fa49fe1",
    ),
}
SPARSE = {
    "game": [
        "/zh_CN/gamedata/levels/",
        "/zh_CN/gamedata/battle/cooperate_battle_table.json",
        *[
            f"/zh_CN/gamedata/excel/{name}.json"
            for name in (
                "activity_table",
                "character_table",
                "stage_table",
                "enemy_handbook_table",
                "roguelike_topic_table",
                "skill_table",
                "range_table",
                "uniequip_table",
                "zone_table",
                "char_patch_table",
                "crisis_table",
                "crisis_v2_table",
                "roguelike_table",
                "sandbox_table",
                "sandbox_perm_table",
            )
        ],
    ],
    "maa": ["/resource/Arknights-Tile-Pos/easy_*.json"],
}


def fetch(name, repo, sha):
    folder = ROOT / name
    url = f"https://github.com/{repo}.git"
    if not folder.exists():
        run(["git", "init", "-q", str(folder)], check=True)
        run(["git", "remote", "add", "origin", url], cwd=folder, check=True)
    if (
        not (folder / ".git").is_dir()
        or check_output(["git", "remote", "get-url", "origin"], cwd=folder, text=True).strip()
        != url
    ):
        raise RuntimeError(f"Unexpected checkout in {folder}")
    if run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=folder).returncode:
        if name in SPARSE:
            run(
                ["git", "sparse-checkout", "set", "--no-cone", *SPARSE[name]],
                cwd=folder,
                check=True,
            )
        run(
            ["git", "fetch", "--depth=1", "--filter=blob:none", "origin", sha],
            cwd=folder,
            check=True,
        )
        run(["git", "checkout", "--detach", sha], cwd=folder, check=True)
    if check_output(
        ["git", "rev-parse", "HEAD"], cwd=folder, text=True
    ).strip() != sha or check_output(["git", "status", "--porcelain", "-uno"], cwd=folder):
        raise RuntimeError(f"Expected clean {sha} in {folder}")


if __name__ == "__main__":
    ROOT.mkdir(exist_ok=True)
    for name, pin in PINS.items():
        fetch(name, *pin)
