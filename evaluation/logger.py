"""E 维护。每局独立目录，拒绝复用局号。"""

import json
import re
import time
from pathlib import Path

from contracts import check


class RunLog:
    def __init__(self, root: Path, run_id: str):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
            raise ValueError("局号仅用字母数字、横线、下划线")
        self.folder = root / run_id
        self.folder.mkdir(parents=True, exist_ok=False)
        self.run_id = run_id
        self.start = time.monotonic_ns()
        self.path = self.folder / "events.jsonl"

    def emit(self, event, **fields):
        row = check(
            dict(
                run_id=self.run_id,
                event=event,
                t_ms=(time.monotonic_ns() - self.start) // 1_000_000,
                **fields,
            )
        )
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        if event == "result":
            (self.folder / "result.json").write_text(
                json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        return row
