"""E 维护。显式选择数据来源，默认拒绝把样例混入实战。"""

from contracts import Result


def summarize(rows, *, mode="live"):
    seen = set()
    wins = complete = 0
    for row in rows:
        r = Result.model_validate(row)
        if r.mode != mode or r.run_id in seen:
            raise ValueError("数据来源不符或局号重复")
        seen.add(r.run_id)
        wins += int(not r.manual and r.outcome == "win")
        complete += int(not r.manual and r.outcome != "interrupted")
    n = len(seen)
    return dict(
        started=n, autonomous_wins=wins, completed=complete, win_rate=wins / n if n else None
    )
