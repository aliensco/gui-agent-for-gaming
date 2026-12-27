"""Recover one specific interrupted Android recording, without implying original timing."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

EVENTS = "71f8860bf72d63e2d85e845c869e0cabbc3acc37283137db40d315d2834a3f4b"
SOURCE = "f724dd3e5f99a532601b7c19ea5f599d5c99ba56a6555f3ae5467944e951134b"
OVERLAP = "168ca894706b4f5df9cc1a35a52238ecedd729dc0da8ac509ad311000f9415d6"
COUNT = 4226
SLICES = "3b96217e946ab1f9b711de53dcb76f631dd29683b1f3683c0421d2acb4ba4aea"
FPS = 25
WARNING = "第12局录屏中断。恢复的是原始画面顺序，固定25帧/秒回放；原始逐帧时刻丢失。不可用来测延迟或认定胜负。"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def avcc(backup):
    """Only take decoder parameter sets from this run's second stream, no pictures."""
    require(sha(backup) == OVERLAP, "需要原登记局的续片")
    with backup.open("rb") as f:
        f.seek(-16384, os.SEEK_END)
        data = f.read()
    i = data.index(b"avcC") + 4
    require(data[i] == 1 and data[i + 4] & 3 == 3 and data[i + 5] & 31 == 1, "非预期单SPS")
    n = int.from_bytes(data[i + 6 : i + 8], "big")
    a = data[i + 8 : i + 8 + n]
    k = i + 8 + n
    require(data[k] == 1, "非预期单PPS")
    n = int.from_bytes(data[k + 1 : k + 3], "big")
    b = data[k + 3 : k + 3 + n]
    require(a[0] & 31 == 7 and b[0] & 31 == 8, "缺少解码参数集")
    return a, b


def units(path, damaged=False):
    """Walk length-prefixed AVCC slices, never decode or synthesize missing pictures."""
    with path.open("rb") as f:
        size = path.stat().st_size
        if damaged:
            require(sha(path) == SOURCE, "只接受本次已登记的损坏源")
            f.seek(3215)
            require(f.read(8) == b"????mdat", "源文件布局异常")
            end = size
        else:
            while f.tell() < size:
                start = f.tell()
                length = int.from_bytes(f.read(4), "big")
                kind = f.read(4)
                if length == 1:
                    length = int.from_bytes(f.read(8), "big")
                require(8 <= length <= size - start, "容器布局异常")
                if kind == b"mdat":
                    end = start + length
                    break
                f.seek(start + length)
            else:
                raise ValueError("缺少mdat")
        while f.tell() < end:
            n = int.from_bytes(f.read(4), "big")
            require(0 < n <= min(end - f.tell(), 2**22), "残缺图像单元")
            nal = f.read(n)
            require(len(nal) == n, "数据截断")
            kind = nal[0] & 31
            if not damaged and kind in (7, 8):
                continue
            require(kind in (1, 5), "未知编码单元")
            yield nal


def slice_digest(path, damaged=False, dest=None):
    h = hashlib.sha256()
    n = 0
    for nal in units(path, damaged):
        n += 1
        h.update(len(nal).to_bytes(4, "big"))
        h.update(nal)
        if dest:
            dest.write(b"\x00\x00\x00\x01" + nal)
    require(n == COUNT, "编码帧数不符")
    return h.hexdigest()


def create(private, dest):
    from .share_video import ffmpeg

    params = avcc(private / "backup.mp4")
    with TemporaryDirectory(dir=dest.parent) as tmp:
        stream = Path(tmp) / "slices.h264"
        with stream.open("xb") as f:
            for n in params:
                f.write(b"\x00\x00\x00\x01" + n)
            expected = slice_digest(private / "raw.mp4", True, f)
        subprocess.run(
            [
                ffmpeg(),
                "-v",
                "error",
                "-nostdin",
                "-n",
                "-threads",
                "1",
                "-r",
                str(FPS),
                "-f",
                "h264",
                "-i",
                str(stream),
                "-map_metadata",
                "-1",
                "-an",
                "-c:v",
                "copy",
                "-movflags",
                "+faststart",
                str(dest),
            ],
            check=True,
        )
    require(expected == slice_digest(dest), "重封装后图像载荷不同")
    return expected


def verify_partial(row, meta, folder):
    """Only exempt the known missing PTS table. Check every original AVC picture."""
    clips = meta["clips"]
    require(
        row["slot"] == "F1-00"
        and row["events_sha256"] == EVENTS
        and row["source_sha256"] == SOURCE
        and row["outcome"] == "interrupted"
        and row["settlement"] is None
        and row["stars"] is None
        and len(clips) == 1
        and meta["terminal"] == "battle"
        and meta["log_outcomes"] == ["abort"]
        and meta["covers_formation_to_result"] is False
        and meta["stable_badges"] is None,
        "恢复片不得用于已结算场次",
    )
    require(
        meta["recovery"]
        == dict(
            timing="estimated",
            fps=FPS,
            lossless_avc_payload=True,
            parameter_source=OVERLAP,
            description=WARNING,
        ),
        "恢复片缺失时间轴说明",
    )
    c = clips[0]
    require(
        c["timebase_reconstructed"] is True
        and c["frames_and_pts_checked_against_source"] is False
        and c["frames"] == COUNT
        and c["cutoff_s"] is None
        and abs(c["last_pts_s"] - (COUNT - 1) / FPS) < 0.0001
        and abs(c["max_pts_gap_s"] - 1 / FPS) < 0.0001
        and c["slice_sha256"] == SLICES == slice_digest(folder / "trial.mp4"),
        "恢复片与原始图像序列不符",
    )


def export(private, folder):
    import cv2

    from .formal_video import scan, templates

    cv2.setNumThreads(1)
    events = folder / "events.jsonl"
    require(sha(events) == EVENTS, "需要第12局的已登记事件")
    logs = [json.loads(line) for line in events.read_text(encoding="utf-8").splitlines()]
    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    require(
        result["events_sha256"] == EVENTS
        and result["source_sha256"] == SOURCE
        and result["outcome"] == "interrupted"
        and logs[-2]["event"] == "abort",
        "不是登记的中断",
    )
    require(
        not (folder / "video.json").exists() and not (folder / "trial.mp4").exists(), "禁止覆盖"
    )
    with TemporaryDirectory(dir=folder) as tmp:
        target = Path(tmp) / "trial.mp4"
        payload = create(private, target)
        state, times, _ = scan(target, templates("2-2"), True)
        require(
            state["terminal"] == "battle"
            and state["cutoff_s"] is None
            and len(times) == COUNT
            and max(abs(t - i / FPS) for i, t in enumerate(times)) < 1e-4,
            "恢复片未全程通过战斗界面与帧序检查",
        )
        rec = next(e["utc"] for e in logs if e["event"] == "recording")
        clip = dict(
            filename="trial.mp4",
            capture_request_utc=rec,
            source_sha256=SOURCE,
            source_bytes=(private / "raw.mp4").stat().st_size,
            frames=COUNT,
            first_pts_s=times[0],
            last_pts_s=times[-1],
            start_s=0,
            end_s=times[-1],
            max_pts_gap_s=1 / FPS,
            masked_frames=0,
            bytes=target.stat().st_size,
            sha256=sha(target),
            frames_and_pts_checked_against_source=False,
            timebase_reconstructed=True,
            slice_sha256=payload,
            **state,
        )
        meta = dict(
            stage="2-2",
            slot="F1-00",
            group="F",
            group_trial=True,
            mode="ark-adb",
            events_sha256=EVENTS,
            log_outcomes=["abort"],
            terminal="battle",
            stable_badges=None,
            covers_formation_to_result=False,
            synchronization=None,
            source_backup_present=True,
            recovery=dict(
                timing="estimated",
                fps=FPS,
                lossless_avc_payload=True,
                parameter_source=OVERLAP,
                description=WARNING,
            ),
            video=dict(
                size=[1280, 720],
                retained_xywh=[0, 46, 400, 346],
                audio_streams=0,
                source_metadata_removed=True,
            ),
            clips=[clip],
        )
        info = Path(tmp) / "video.json"
        info.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        target.rename(folder / "trial.mp4")
        info.rename(folder / "video.json")
        return payload


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("private", type=Path)
    p.add_argument("folder", type=Path)
    a = p.parse_args()
    print(export(a.private, a.folder))
