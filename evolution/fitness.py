"""D 维护。仅对同关、同代、每个组合一局的完整配对评分。"""

from evaluation.metrics import summarize

from .population import pairings


def scores(rows, space=("P1", "P2"), economy=("E1", "E2"), *, mode="live"):
    summarize(rows, mode=mode)
    pairs = {(r["p_id"], r["e_id"]) for r in rows}
    if (
        len({r["stage"] for r in rows}) != 1
        or len(rows) != len(pairs)
        or pairs != set(pairings(space, economy))
    ):
        raise ValueError("需要同一关卡的一轮完整、不重复配对")
    return {
        key: {
            name: summarize([r for r in rows if r[key] == name], mode=mode)["win_rate"]
            for name in names
        }
        for key, names in [("p_id", space), ("e_id", economy)]
    }
