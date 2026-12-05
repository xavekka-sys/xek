#!/usr/bin/env python3
"""Build the vertical Instagram reel (1080x1920, 30 fps).

Inputs (in this folder):
  shots/v1.mp4 v2.mp4 v3a.mp4 v3b.mp4 v4.mp4 v6.mp4   AI clips (Seedance / Veo)
  assets/voiceover.mp3                                 ElevenLabs narration (~54 s)
  assets/words.json                                    word timings for captions.srt
  overlay frames (PNG sequence rendered from overlay.html by render_overlay.js)

Usage: python3 assemble_reel.py <overlay_frames_dir> [out.mp4]
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
W, H, FPS = 1080, 1920, 30
TOTAL = 56.0

# (clip, start on timeline, end on timeline); None = navy filler under a full-frame HTML scene
TIMELINE = [
    ("v1.mp4", 0.0, 8.7),
    ("v2.mp4", 8.7, 19.6),
    ("v3a.mp4", 19.6, 25.3),
    ("v3b.mp4", 25.3, 31.0),
    ("v4.mp4", 31.0, 37.8),
    (None, 37.8, 43.7),      # HTML calendar scene
    ("v6.mp4", 43.7, 50.1),
    (None, 50.1, TOTAL),     # HTML title scene
]


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                 "-of", "csv=p=0", str(p)], capture_output=True, text=True,
                                check=True).stdout)


def loudnorm(path, target=-14):
    """Two-pass loudnorm filter string for one file."""
    err = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af",
                          f"loudnorm=I={target}:TP=-1.0:LRA=11:print_format=json", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    m = json.loads(err[err.rindex("{"): err.rindex("}") + 1])
    return (f"loudnorm=I={target}:TP=-1.0:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")


def run(cmd):
    subprocess.run(cmd, check=True)


def srt(words, path):
    def ts(t):
        ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    lines, cur, n = [], [], 0
    for w in words:
        cur.append(w)
        if w["text"][-1] in ".!?" or len(cur) >= 8:
            n += 1
            lines += [str(n), f"{ts(cur[0]['start'])} --> {ts(cur[-1]['end'])}",
                      " ".join(x["text"] for x in cur), ""]
            cur = []
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    frames = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "reel.mp4"
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        parts = []
        for i, (clip, a, b) in enumerate(TIMELINE):
            seg = b - a
            dst = tmp / f"p{i}.mp4"
            if clip is None:
                run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                     f"color=c=0x101B33:s={W}x{H}:r={FPS}:d={seg:.3f}",
                     "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(dst)])
            else:
                src = ROOT / "shots" / clip
                d = dur(src)
                slow = f"setpts={seg / d:.5f}*PTS," if d < seg else ""   # stretch if clip is short
                vf = (f"{slow}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                      f"setsar=1,fps={FPS},format=yuv420p")
                run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-an", "-vf", vf,
                     "-t", f"{seg:.3f}", "-c:v", "libx264", "-crf", "14", str(dst)])
            parts.append(dst)
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        base = tmp / "base.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
             "-c", "copy", str(base)])

        vo = ROOT / "assets" / "voiceover.mp3"
        fc = (f"[0:v][1:v]overlay=0:0:format=auto,format=yuv420p[v];"
              f"[2:a]{loudnorm(vo)},aresample=48000,"
              f"apad,atrim=0:{TOTAL}[a]")
        run(["ffmpeg", "-y", "-v", "error", "-stats", "-i", str(base),
             "-framerate", str(FPS), "-i", str(frames / "f%05d.png"), "-i", str(vo),
             "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
             "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-profile:v", "high",
             "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", "-t", f"{TOTAL}", str(out)])

    srt(json.load(open(ROOT / "assets" / "words.json")), out.with_suffix(".srt"))
    print(f"wrote {out} ({dur(out):.2f}s) and {out.with_suffix('.srt').name}")


if __name__ == "__main__":
    main()
