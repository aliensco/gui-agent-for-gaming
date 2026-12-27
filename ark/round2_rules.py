"""Small pure rules shared by the controller and offline transcript verifier."""


def legal_opening(raw, state, board):
    accepted = []
    used, occupied = set(), list(state["occupied"])
    names = {c["name"] for c in state["cards"]}
    for a in raw:
        op, tile, facing = a["operator"], a["tile"], a["direction"]
        if (
            op in names
            and op not in used
            and tile not in occupied
            and tile in board["legal"].get(op, [])
            and dict(tile=tile, direction=facing) in board["directions"]
        ):
            accepted.append(a)
            used.add(op)
            occupied.append(tile)
    return accepted[:8]


def valid_exchange(event, previous, confirmed):
    evidence = event.get("exchange")
    if not evidence or not previous or previous.get("exchange") != evidence:
        return False
    return (
        previous["image"] != event["image"]
        and previous["action"] == event["action"]
        and previous["ok"] is False
        and previous["absent"] is True
        and previous["located"] is True
        and previous["after"]["slots"] == event["before"]["slots"] == event["after"]["slots"]
        and evidence["departed"] in confirmed
        and evidence["before_visible"] is True
        and evidence["after_visible"] is False
        and evidence["cooldown_added"] is True
    )
