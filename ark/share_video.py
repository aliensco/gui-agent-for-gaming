"""Make a silent 1280x720 H.264 review copy. Only the rating crop survives from --after."""

import argparse
import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2


def ffmpeg():
    bundled = Path(__file__).resolve().parents[2] / "work/ffbin/imageio_ffmpeg/binaries"
    binary = (
        os.environ.get("IMAGEIO_FFMPEG_EXE")
        or next(bundled.glob("ffmpeg-win-x86_64-v7.1.exe"), None)
        or shutil.which("ffmpeg")
    )
    if not binary:
        try:
            import imageio_ffmpeg
        except ImportError as error:
            raise RuntimeError("Install imageio-ffmpeg==0.6.0 or put FFmpeg 7 on PATH") from error
        binary = imageio_ffmpeg.get_ffmpeg_exe()
    return str(binary)


def timeline(path, check_from=None, *, verified=None, full_black=False):
    """Read actual presentation times, including skipped or variable-rate intervals."""
    if full_black and (check_from is None or not math.isfinite(check_from) or check_from < 0):
        raise ValueError("A full-frame mask needs a finite, nonnegative cutoff")
    cap = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    times = []
    peak = 0
    try:
        if not cap.isOpened() or (cap.get(3), cap.get(4)) != (1280, 720):
            raise ValueError("Only 1280x720 video is supported")
        while cap.grab():
            pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if not math.isfinite(pts) or (times and pts <= times[-1]):
                raise ValueError("Missing or nonmonotonic presentation timestamps")
            times.append(pts)
            if check_from is not None and pts >= check_from:
                ok, frame = cap.retrieve()
                if not ok:
                    raise ValueError("Failed to decode a masked frame")
                # Include every border pixel, with minimal H.264 rounding tolerance.
                outside = (frame,) if full_black else (frame[:46], frame[392:], frame[46:392, 400:])
                peak = max(peak, *(int(part.max()) for part in outside))
                if peak > (0 if full_black else 8):
                    raise ValueError(f"Mask check failed at {pts:.6f}s")
    finally:
        cap.release()
    if not times:
        raise ValueError("No video frames")
    if full_black and times[-1] < check_from:
        raise ValueError("No frames at or beyond the privacy cutoff")
    if verified is not None and check_from is not None:
        verified["peak_bgr_outside_crop"] = peak
    return times


def redact(source, target, after, *, times=None, full_black=False):
    source, target = Path(source).resolve(strict=True), Path(target).absolute()
    if not math.isfinite(after) or after < 0:
        raise ValueError("--after must be a finite nonnegative number of seconds")
    if target.suffix.lower() != ".mp4" or target.exists() or target.is_symlink():
        raise ValueError("Choose a new .mp4 path; existing files are never replaced")
    if times is None:
        times = timeline(source)
    if after > times[-1]:
        raise ValueError("Cutoff lies beyond the last frame; refusing an unmasked copy")
    target.parent.mkdir(parents=True, exist_ok=True)
    # Keep x=[0,400), y=[46,392). Even boundaries align with 4:2:0 chroma samples.
    boxes = [(0, 0, 1280, 46), (400, 46, 880, 346), (0, 392, 1280, 328)]
    if full_black:
        boxes = [(0, 0, 1280, 720)]
    cutoff = format(after, ".15g")
    filters = ",".join(
        f"drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill:enable='gte(t,{cutoff})'"
        for x, y, w, h in boxes
    )
    # Leave luma headroom below display black to absorb edge ringing at y=46.
    filters += f",lutyuv=y='if(eq(val,16),0,val)':enable='gte(t,{cutoff})'"
    with TemporaryDirectory(dir=target.parent, prefix=".share-") as temp:
        out = Path(temp) / "silent.mp4"
        args = [
            ffmpeg(),
            "-hide_banner",
            "-nostdin",
            "-v",
            "error",
            "-n",
            "-copyts",
            "-start_at_zero",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-map_metadata",
            "-1",
            "-map_metadata:s:v",
            "-1",
            "-map_chapters",
            "-1",
            "-vf",
            filters,
            "-fps_mode",
            "passthrough",
            "-enc_time_base",
            "demux",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-threads",
            "2",
            "-bf",
            "0",
            "-force_key_frames",
            f"expr:gte(t,{cutoff})*eq(n_forced,0)",
            "-flags:v",
            "+bitexact",
            "-fflags",
            "+bitexact",
            "-bsf:v",
            "filter_units=remove_types=6",
            "-movflags",
            "+faststart",
            str(out),
        ]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0
        )
        subprocess.run(args, check=True, creationflags=flags)
        verified = {}
        observed = timeline(out, after, verified=verified, full_black=full_black)
        if len(times) != len(observed) or any(abs(a - b) > 0.0001 for a, b in zip(times, observed)):
            raise ValueError("Frame count or timeline changed")
        if os.name == "nt":
            out.rename(target)
        else:
            os.link(out, target)
    return dict(
        frames=len(times),
        last_pts_s=times[-1],
        after_s=after,
        masked_frames=sum(t >= after for t in observed),
        crop_xywh=[0, 0, 0, 0] if full_black else [0, 46, 400, 346],
        **verified,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument(
        "--after", type=float, required=True, help="Inclusive cutoff in video seconds"
    )
    args = parser.parse_args()
    print(json.dumps(redact(args.source, args.target, args.after)))


if __name__ == "__main__":
    main()
