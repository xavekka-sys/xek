#!/usr/bin/env python3
"""Assemble the time-dilation explainer from Higgsfield shots + voiceover.

Folder layout expected (run from that folder, or pass --dir):
    shots/shot1.mp4 ... shots/shot7.mp4
    voiceover.mp3
    music.mp3            (optional)

Outputs: final.mp4 (H.264 / AAC / yuv420p, 1920x1080, 24 fps) and captions.srt

Requires ffmpeg + ffprobe on PATH and Pillow (pip install pillow).
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 24
XFADE = 0.3
SHOT_LENGTHS = [9, 9, 12, 8, 7, 8, 4]  # on-screen length of each shot, total 57 s

NAVY_BAR = (0x0A, 0x12, 0x24, int(255 * 0.70))
GOLD = (0xFF, 0xC4, 0x50, 255)
TEAL = (0x2A, 0x9D, 0x8F, 255)
CREAM = (0xF6, 0xEE, 0xE0, 255)
WHITE = (255, 255, 255, 255)

CAPTIONS = [
    (0.0, 4.6, "A ship leaves Earth for Tau Ceti, almost twelve light-years away."),
    (4.6, 8.6, "Its engine pushes at one and a half g, the whole way."),
    (8.6, 13.0, "Push long enough and it gets close to the speed of light. Close, never past it."),
    (13.0, 18.0, "At the halfway mark: about 99.5% of light speed."),
    (18.0, 24.0, "Here's the strange part. Near light speed, time slows down for the traveler."),
    (24.0, 30.0, "At top speed, one second on board equals about ten seconds on Earth."),
    (30.0, 37.5, "Halfway there, the ship flips around and brakes, so the effect builds up, then fades."),
    (37.5, 45.0, "Add it all up: the crew ages about four years. Earth: about thirteen."),
    (45.0, 52.5, "Nobody cheated time. Both clocks are right. They took different paths through spacetime."),
    (52.5, 57.0, "A trip to the stars is a one-way ticket to the future."),
]

# (start, end, text, colour, size, anchor_x, anchor_y)  anchors are fractions of the frame,
# text is centred on (anchor_x, anchor_y).
OVERLAYS = [
    (1.0, 9.0, "11.9 light-years", GOLD, 84, 0.50, 0.10),
    (4.6, 9.0, "Thrust: 1.5 g", TEAL, 60, 0.50, 0.19),
    (13.0, 18.0, "99.5% of light speed", GOLD, 76, 0.76, 0.42),
    (24.0, 30.0, "1 second on board = ~10 seconds on Earth", GOLD, 68, 0.50, 0.10),
    (38.0, 45.0, "SHIP 3.9 years", GOLD, 72, 0.27, 0.12),
    (38.0, 45.0, "EARTH 13.1 years", GOLD, 72, 0.73, 0.12),
    (47.0, 53.0, "Both clocks are right.", GOLD, 84, 0.50, 0.12),
    (53.0, 57.0, "Time Dilation", GOLD, 150, 0.50, 0.42),
    (53.0, 57.0, "the science behind Project Hail Mary", CREAM, 62, 0.50, 0.56),
]

FONT_CANDIDATES = {
    "bold": [
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/Library/Fonts/Inter-Bold.otf",
        "C:/Windows/Fonts/arialbd.ttf",
        "DejaVuSans-Bold.ttf",
    ],
    "regular": [
        "/usr/share/fonts/opentype/inter/Inter-Medium.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/Library/Fonts/Inter-Medium.otf",
        "C:/Windows/Fonts/arial.ttf",
        "DejaVuSans.ttf",
    ],
}


def font(kind, size):
    for path in FONT_CANDIDATES[kind]:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    sys.exit(f"No {kind} font found; install DejaVu Sans or Inter.")


def run(cmd):
    print("+", " ".join(str(c) for c in cmd[:6]), "..." if len(cmd) > 6 else "")
    subprocess.run(cmd, check=True)


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def fmt_srt(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(path, captions):
    lines = []
    for i, (a, b, text) in enumerate(captions, 1):
        lines += [str(i), f"{fmt_srt(a)} --> {fmt_srt(b)}", text, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def caption_png(text, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fnt = font("regular", 46)
    lines = wrap(d, text, fnt, W * 0.80)
    line_h = 60
    pad = 26
    bar_h = line_h * len(lines) + pad * 2
    top = H - 70 - bar_h
    d.rectangle([0, top, W, top + bar_h], fill=NAVY_BAR)
    for i, line in enumerate(lines):
        d.text((W / 2, top + pad + line_h * i + line_h / 2), line, font=fnt, fill=WHITE, anchor="mm")
    img.save(path)


def overlay_png(text, colour, size, ax, ay, path):
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    fnt = font("bold", size)
    # soft dark outline keeps gold text legible over bright shots
    d.text((W * ax, H * ay), text, font=fnt, fill=colour, anchor="mm",
           stroke_width=max(2, size // 22), stroke_fill=(0x10, 0x1B, 0x33, 200))
    img.save(path)


def normalise_shot(src, dst, seg_len):
    """Scale/crop to 1920x1080 @24fps and make exactly seg_len seconds (trim or slow down)."""
    dur = probe_duration(src)
    speed = ""
    if dur < seg_len:  # too short: slow it down so it fills the slot
        speed = f"setpts={seg_len / dur:.6f}*PTS,"
    vf = (f"{speed}scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
          f"setsar=1,fps={FPS},format=yuv420p")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-an", "-vf", vf,
         "-t", f"{seg_len:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
         str(dst)])


def loudnorm_filter(path, target_i, tp=-1.5, lra=11):
    """Two-pass loudnorm: measure first, then return a filter string with measured values."""
    res = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path), "-af",
         f"loudnorm=I={target_i}:TP={tp}:LRA={lra}:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr
    m = json.loads(res[res.rindex("{"): res.rindex("}") + 1])
    return (f"loudnorm=I={target_i}:TP={tp}:LRA={lra}:"
            f"measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:"
            f"offset={m['target_offset']}:linear=true")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".", help="project folder (default: current)")
    args = ap.parse_args()
    root = Path(args.dir).resolve()

    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            sys.exit(f"{tool} not found on PATH")
    shots = [root / "shots" / f"shot{i}.mp4" for i in range(1, 8)]
    vo = root / "voiceover.mp3"
    music = root / "music.mp3"
    missing = [str(p) for p in shots + [vo] if not p.exists()]
    if missing:
        sys.exit("Missing: " + ", ".join(missing))

    vo_dur = probe_duration(vo)
    lengths = list(SHOT_LENGTHS)
    base_total = sum(lengths)
    if vo_dur > base_total:  # stretch the last shot so picture covers the narration
        lengths[-1] += vo_dur - base_total
    total = sum(lengths)
    print(f"voiceover {vo_dur:.2f}s, video {total:.2f}s")

    # Each crossfade eats XFADE seconds, so every shot except the last gets XFADE extra.
    # That keeps the cuts at 9, 18, 30, 38, 45, 53 s and the total at 57 s.
    seg_lens = [l + XFADE for l in lengths[:-1]] + [lengths[-1]]

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        norm = []
        for i, (src, seg) in enumerate(zip(shots, seg_lens), 1):
            dst = tmp / f"n{i}.mp4"
            normalise_shot(src, dst, seg)
            norm.append(dst)

        # caption + overlay PNGs: (path, start, end)
        layers = []
        for i, (a, b, text) in enumerate(CAPTIONS):
            p = tmp / f"cap{i}.png"
            caption_png(text, p)
            layers.append((p, a, b))
        for i, (a, b, text, col, size, ax, ay) in enumerate(OVERLAYS):
            p = tmp / f"ov{i}.png"
            overlay_png(text, col, size, ax, ay, p)
            layers.append((p, a, b))
        # last caption / title run to the end if the last shot was stretched
        layers = [(p, a, total if b >= base_total else b) for p, a, b in layers]

        inputs = []
        for p in norm:
            inputs += ["-i", str(p)]
        for p, a, b in layers:
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{b - a:.3f}", "-i", str(p)]
        n_shots = len(norm)
        vo_idx = n_shots + len(layers)
        inputs += ["-i", str(vo)]
        has_music = music.exists()
        if has_music:
            inputs += ["-i", str(music)]

        fc = []
        # crossfade chain
        prev, offset = "[0:v]", 0.0
        for k in range(1, n_shots):
            offset += seg_lens[k - 1] - XFADE
            out = f"[x{k}]"
            fc.append(f"{prev}[{k}:v]xfade=transition=fade:duration={XFADE}:offset={offset:.3f}{out}")
            prev = out
        # timed text layers with short fades
        f = 0.25
        for j, (_, a, b) in enumerate(layers):
            idx = n_shots + j
            d = b - a
            fc.append(f"[{idx}:v]format=rgba,fade=t=in:st=0:d={f}:alpha=1,"
                      f"fade=t=out:st={d - f:.3f}:d={f}:alpha=1,"
                      f"setpts=PTS-STARTPTS+{a}/TB[t{j}]")
            out = f"[v{j}]"
            fc.append(f"{prev}[t{j}]overlay=0:0:eof_action=pass{out}")
            prev = out
        fc.append(f"{prev}format=yuv420p[vout]")

        # audio
        fc.append(f"[{vo_idx}:a]{loudnorm_filter(vo, -16)},aresample=48000,"
                  f"apad,atrim=0:{total:.3f}[voice]")
        if has_music:
            m_idx = vo_idx + 1
            fc.append(f"[{m_idx}:a]{loudnorm_filter(music, -40)},aresample=48000,"
                      f"aloop=loop=-1:size=2e9,atrim=0:{total:.3f},"
                      f"afade=t=in:st=0:d=2,afade=t=out:st={total - 3:.3f}:d=3[mus]")
            fc.append("[voice][mus]amix=inputs=2:duration=first:normalize=0,"
                      "alimiter=limit=0.89[aout]")
        else:
            fc.append("[voice]anull[aout]")

        script = tmp / "filter.txt"
        script.write_text(";\n".join(fc))
        out_mp4 = root / "final.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-stats", *inputs,
             "-filter_complex_script", str(script),
             "-map", "[vout]", "-map", "[aout]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
             "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
             "-movflags", "+faststart", "-t", f"{total:.3f}", str(out_mp4)])

    srt_caps = [(a, total if b >= base_total else b, t) for a, b, t in CAPTIONS]
    write_srt(root / "captions.srt", srt_caps)

    final_dur = probe_duration(out_mp4)
    diff = abs(final_dur - vo_dur)
    print(f"final.mp4 {final_dur:.2f}s, voiceover {vo_dur:.2f}s, difference {diff:.2f}s")
    if diff > 0.5:
        print("WARNING: final duration differs from the voiceover by more than 0.5 s "
              "(voiceover is shorter than 57 s; trim the shot lengths or re-record).")
        sys.exit(1)
    print("OK: wrote final.mp4 and captions.srt")


if __name__ == "__main__":
    main()
