"""按人民币微元记账。发送前原子预留，收到可信 usage 后按未命中峰值结算。"""

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

LIMIT = 100_000_000
MAX_OUTPUT = 768
# 单次请求预留整个 1M 上下文 + 最多 768 输出 token。仅适用 deepseek-flash。
HOLD = 1_048_576 * 2 + MAX_OUTPUT * 8


class BudgetExceeded(RuntimeError):
    pass


def ledger_path():
    home = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
    return home / "gui-agent-for-gaming" / "deepseek.sqlite3"


class Budget:
    def __init__(self, path: Path, limit: int = LIMIT):
        if not 0 < limit <= LIMIT:
            raise ValueError("预算必须在 0 到 100 元之间")
        self.limit = limit
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, amount INTEGER NOT NULL, pending INTEGER NOT NULL)"
            )

    def totals(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT coalesce(sum(amount),0), coalesce(sum(pending),0) FROM calls"
            ).fetchone()

    def reserve(self):
        ref = uuid4().hex
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            used = db.execute("SELECT coalesce(sum(amount),0) FROM calls").fetchone()[0]
            if used + HOLD > self.limit:
                raise BudgetExceeded("可用预算不足以预留本次请求")
            db.execute("INSERT INTO calls VALUES (?,?,1)", (ref, HOLD))
        return ref

    def settle(self, ref, usage):
        inp, out = usage["prompt_tokens"], usage["completion_tokens"]
        if (
            type(inp) is not int
            or type(out) is not int
            or not (0 < inp <= 1048576 and 0 <= out <= MAX_OUTPUT)
        ):
            raise ValueError("用量异常，保留预留额")
        amount = 2 * inp + 8 * out
        with closing(sqlite3.connect(self.path)) as db, db:
            changed = db.execute(
                "UPDATE calls SET amount=?,pending=0 WHERE id=? AND pending=1", (amount, ref)
            )
            if changed.rowcount != 1:
                raise ValueError("无效或已结算的请求")
        return amount
