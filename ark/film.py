"""Offline, source-bound frame review of the single 1-7 pilot. No emulator or API."""

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

# Human-reviewed PTS landmarks in milliseconds. These labels apply to ONE recording.
VIDEO_SHA = "decf454be5f7ac20eb21fdd81d840e5ec87d8295df349c5f7a2e3ab8a6555b21"
LOG_SHA = "67470f22d13bf4b0d3e65745fdd9426e90f8788583b9946c57f5d18dfe8e68de"
PHASES = ("before", "drag", "hover", "selector", "arrow", "after")
MARKS = (
    (36912, 37999, 38067, 38450, 48567, 48968),
    (57781, 58369, 58433, 58718, 125404, 125990),
    (135722, 136374, 136474, 136876, 144200, 144816),
    (166491, 167109, 167360, 167680, 174617, 175320),
)
# Left junction, normal camera. Keys are (column,row), values are ground/high tile centers.
CENTERS = {
    (1, 2): (214, 216),
    (2, 2): (332, 242),
    (3, 2): (434, 242),
    (1, 3): (206, 329),
    (2, 3): (315, 329),
    (1, 4): (162, 405),
    (2, 4): (296, 427),
    (3, 4): (411, 427),
}


def _sha(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def gestures(events):
    """Use monotonic host times, never a nominal frame rate or the user-facing clock."""
    starts = [e["t_ms"] for e in events if e["event"] == "recording"]
    if len(starts) != 1:
        raise ValueError("Expected one recording start")
    start = starts[0]
    swipes = [e for e in events if e.get("kind") == "swipe"]
    decisions = [e for e in events if e["event"] == "decision"]
    if not decisions or len(swipes) != 4 * len(decisions):
        raise ValueError("Incomplete deployment or receipt")
    pairs = []
    previous = start
    for i, decision in enumerate(decisions):
        pick = decision["response"]["pick"]
        choices = decision["context"]["choices"]
        if not 1 <= pick <= len(choices):
            raise ValueError("Invalid candidate")
        chosen = choices[pick - 1]
        record = dict(
            operator=chosen["operator"],
            requested_tile=list(map(int, chosen["tile"].split(","))),
            requested_direction=chosen["direction"],
        )
        for j, (name, reason) in enumerate(
            (("place", "place-" + chosen["operator"]), ("face", "direction-" + chosen["direction"]))
        ):
            k = 4 * i + 2 * j
            sent, done = swipes[k : k + 2]
            if (sent["event"], done["event"]) != ("dispatch", "returned") or not (
                sent["reason"] == done["reason"] == reason
                and previous <= sent["t_ms"] <= done["t_ms"]
            ):
                raise ValueError("Swipe order or receipt mismatch")
            record[name] = dict(
                sent_ms=sent["t_ms"] - start,
                returned_ms=done["t_ms"] - start,
                params=sent["params"],
            )
            previous = done["t_ms"]
        pairs.append(record)
    return start, pairs


def read_marks(video, marks):
    """Decode in order. Random access by frame number drifts on this variable-rate MP4."""
    cap = cv2.VideoCapture(str(video))
    frames, timeline = {}, []
    try:
        while cap.grab():
            pts = round(cap.get(cv2.CAP_PROP_POS_MSEC))
            if timeline and pts < timeline[-1]:
                raise ValueError("Video PTS moved backwards")
            if pts in marks:
                ok, image = cap.retrieve()
                if not ok or pts in frames:
                    raise ValueError(f"Unreadable or ambiguous PTS {pts}")
                frames[pts] = (len(timeline), image)
            timeline.append(pts)
    finally:
        cap.release()
    missing = set(marks) - frames.keys()
    if missing:
        raise ValueError(f"Missing reviewed PTS (ms): {sorted(missing)}")
    return frames, timeline


def _components(mask):
    return cv2.connectedComponentsWithStats(mask)[2][1:].tolist()


def arrow(image, origin):
    """Find the thick bright chevron beyond the thin white selector outline."""
    white = cv2.inRange(image, (223, 223, 223), (255, 255, 255))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    found = []
    for x, y, w, h, area in _components(cv2.morphologyEx(white, cv2.MORPH_OPEN, kernel)):
        dx, dy = x + w / 2 - origin[0], y + h / 2 - origin[1]
        if 65 < y < 530 and 32 <= min(w, h) and max(w, h) <= 110 and area >= 350:
            if 145 < max(abs(dx), abs(dy)) < 400 and min(abs(dx), abs(dy)) < 90:
                label = (
                    ("right" if dx > 0 else "left")
                    if abs(dx) > abs(dy)
                    else ("down" if dy > 0 else "up")
                )
                found.append(dict(direction=label, box=[x, y, w, h]))
    return found[0] if len(found) == 1 else None


def bars(image):
    """Find allied cyan bars at the left junction, independent of the commanded tile."""
    hsv = cv2.cvtColor(image[:550, :580], cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (80, 50, 130), (112, 255, 255))
    result = {}
    for x, y, w, h, area in _components(mask):
        if 65 <= w <= 90 and 3 <= h <= 10 and area >= 180:
            for tile, (cx, cy) in CENTERS.items():
                if abs(x + w / 2 - cx) < 18 and 22 <= y - cy <= 47:
                    result[tile] = [x, y, w, h]
    return result


def visible(images, origin):
    pre, post = bars(images["before"]), bars(images["after"])
    new = post.keys() - pre.keys()
    tile = next(iter(new)) if len(new) == 1 and pre.keys() <= post.keys() else None
    selector = images["selector"][72:555, 64:864]
    red = cv2.countNonZero(cv2.inRange(selector, (0, 0, 138), (65, 65, 255)))
    white = cv2.countNonZero(cv2.inRange(selector, (223, 223, 223), (255, 255, 255)))
    has_selector = red > 2000 and white > 2000 and arrow(images["selector"], origin) is None
    marker = arrow(images["arrow"], origin) if has_selector else None
    green = {}
    for name in ("before", "drag", "hover", "selector"):
        hsv = cv2.cvtColor(images[name][95:550, 430:1100], cv2.COLOR_BGR2HSV)
        green[name] = cv2.countNonZero(cv2.inRange(hsv, (32, 80, 60), (82, 255, 255)))
    return dict(
        green_pixels=green,
        drag_overlay=min(green["drag"], green["hover"]) > 50000
        and max(green["before"], green["selector"]) < 5000,
        selector=dict(red_pixels=red, white_pixels=white, visible=has_selector),
        arrow=marker,
        new_bar=post.get(tile),
        observed_tile=list(tile) if tile else None,
    )


def _save(path, image):
    ok, encoded = cv2.imencode(path.suffix, image)
    if not ok:
        raise ValueError(f"Could not encode {path.name}")
    path.write_bytes(encoded.tobytes())


def extract(source, out):
    movie, log = source / "trial.mp4", source / "events.jsonl"
    if (_sha(movie), _sha(log)) != (VIDEO_SHA, LOG_SHA):
        raise ValueError("This review is only valid for the original 1-7 event log and MP4")
    start, actions = gestures([json.loads(s) for s in log.read_text(encoding="utf-8").splitlines()])
    frames, timeline = read_marks(movie, {t for row in MARKS for t in row})
    gaps = [(a, b) for a, b in zip(timeline, timeline[1:]) if b - a >= 150]
    out.mkdir(parents=True, exist_ok=True)
    overview = []
    for n, (action, times) in enumerate(zip(actions, MARKS, strict=True), 1):
        before, drag, hover, selector, direction, after = times
        place, face = action["place"], action["face"]
        if not (
            before
            < place["sent_ms"]
            <= drag
            < hover
            <= place["returned_ms"]
            < selector
            < face["sent_ms"]
            <= direction
            <= face["returned_ms"]
            < after
        ):
            raise ValueError(f"Reviewed frames outside gesture windows in action {n}")
        images, labels, row = {}, {}, []
        for phase, t in zip(PHASES, times, strict=True):
            index, image = frames[t]
            images[phase] = image
            file = out / f"{n:02d}-{phase}.png"
            _save(file, image)
            labels[phase] = dict(
                file=file.name, frame_zero_based=index, pts_ms=t, sha256=_sha(file)
            )
            if phase in ("drag", "selector", "arrow", "after"):
                thumb = cv2.resize(image, (448, 252), interpolation=cv2.INTER_AREA)
                card = cv2.copyMakeBorder(
                    thumb, 32, 0, 0, 0, cv2.BORDER_CONSTANT, value=(30, 27, 22)
                )
                cv2.putText(
                    card,
                    f"{n:02d}  {phase.upper()}   {t / 1000:.3f}s   #{index}",
                    (9, 22),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (248, 238, 210),
                    1,
                    cv2.LINE_AA,
                )
                row.append(card)
        overview.append(np.hstack(row))
        action["frames"] = labels
        action["visual"] = visible(images, action["place"]["params"][2:4])
        seen = action["visual"]
        action["tile_match"] = (
            seen["observed_tile"] == action["requested_tile"]
            if seen["observed_tile"] is not None
            else None
        )
        action["direction_match"] = (
            seen["arrow"]["direction"] == action["requested_direction"]
            if seen["arrow"] is not None
            else None
        )
        for kind in ("place", "face"):
            cmd = action[kind]
            cmd["pts_gaps_ge_150ms"] = [
                (a, b) for a, b in gaps if a < cmd["returned_ms"] and b > cmd["sent_ms"]
            ]
    report = dict(
        video_sha256=VIDEO_SHA,
        events_sha256=LOG_SHA,
        recording_start_event_ms=start,
        time_basis="event minus recording start, video PTS rounded to ms; approximate alignment",
        review="human-selected frame timestamps with image measurements, one supervised trial",
        decoded_frames=len(timeline),
        last_pts_ms=timeline[-1],
        pts_gaps_ge_150ms=gaps,
        deployments=actions,
    )
    _save(out / "overview.jpg", np.vstack(overview))
    (out / "index.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("runs/ark-17-pilot"))
    parser.add_argument("--out", type=Path, default=Path("runs/ark-film"))
    args = parser.parse_args()
    for item in extract(args.source, args.out)["deployments"]:
        print(
            item["operator"],
            item["requested_tile"],
            item["visual"]["observed_tile"],
            item["visual"]["arrow"],
        )
