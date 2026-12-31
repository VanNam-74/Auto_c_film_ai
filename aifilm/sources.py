import base64
import re
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import mutagen

PLAN_NAMES = ("SHOT_LIST.txt", "SHOT_PLAN.txt", "ANH_KHOA_LIST.txt")
KINDS = {
    "text": {".txt", ".md", ".docx"},
    "image": {".png", ".jpg", ".jpeg", ".webp"},
    "audio": {".mp3", ".m4a", ".wav", ".flac"},
    "video": {".mp4", ".mov", ".mkv", ".webm"},
}
VIDEO_FRAMES = 6
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def kind_of(path):
    return next((k for k, exts in KINDS.items() if path.suffix.lower() in exts), None)


def list_files(folder, picked):
    folder = Path(folder)
    if not folder.is_dir():
        return []
    plan = {n.lower() for n in PLAN_NAMES}
    out = []
    for p in sorted(folder.iterdir(), key=lambda x: x.name.lower()):
        if not p.is_file() or p.name.startswith(("~$", ".")):
            continue
        kind, why, send = kind_of(p), "", True
        if kind is None:
            send, why = False, "Chưa hỗ trợ loại file này"
        elif re.match(r"MP0\d", p.name, re.I):
            send, why = False, "Prompt của các bước, không phải tài liệu nguồn"
        elif p.name.lower() in plan:
            send, why = False, "Kế hoạch cũ"
        if kind and p.name in picked:
            send = bool(picked[p.name])
        out.append({"name": p.name, "size": p.stat().st_size, "kind": kind, "send": send, "why": why})
    return out


def read_text(path):
    path = Path(path)
    if path.suffix.lower() == ".docx":
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        with zipfile.ZipFile(path) as z:
            tree = ElementTree.fromstring(z.read("word/document.xml"))
        return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in tree.iter(ns + "p"))
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1258", "replace")


def audio_text(path):
    info = mutagen.File(path)
    lines = [f"Audio file: {Path(path).name}"]
    if info is None:
        return lines[0] + "\nDuration: UNKNOWN\nEmbedded lyrics: NONE"
    lines.append(f"Duration: {info.info.length:.3f} s (read from the file)")
    lyrics = ""
    for key, value in (info.tags or {}).items():
        if key.startswith("USLT"):
            lyrics = value.text
        elif key in ("\xa9lyr", "lyrics", "LYRICS"):
            lyrics = value[0]
    if lyrics:
        lines.append("The audio itself is not attached and was not listened to. The embedded lyrics below have no "
                     "timestamps, so all lyric and cue timing stays PROVISIONAL.")
        lines.append("Embedded lyrics:\n" + lyrics.replace("\r\n", "\n").replace("\r", "\n").strip())
    else:
        lines.append("Embedded lyrics: NONE. The audio itself is not attached and was not listened to.")
    return "\n".join(lines)


def video_frames(path, count=VIDEO_FRAMES):
    import imageio_ffmpeg
    exe = imageio_ffmpeg.get_ffmpeg_exe()
    hide = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    probe = subprocess.run([exe, "-hide_banner", "-i", str(path)], capture_output=True, creationflags=hide, timeout=60)
    m = re.search(rb"Duration: (\d+):(\d+):([\d.]+)", probe.stderr)
    if not m:
        raise ValueError(f"Không đọc được video {Path(path).name}")
    total = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    out = []
    for i in range(count):
        at = round(total * (i + 0.5) / count, 2)
        shot = subprocess.run(
            [exe, "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
             "-vf", "scale='min(1280,iw)':-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-"],
            capture_output=True, creationflags=hide, timeout=120)
        if shot.stdout:
            out.append((at, shot.stdout))
    if not out:
        raise ValueError(f"Không cắt được ảnh từ video {Path(path).name}")
    return out


def _text(text):
    return {"type": "input_text", "text": text}


def _image(raw, mime):
    return {"type": "input_image", "detail": "high",
            "image_url": f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")}


def to_parts(path):
    path = Path(path)
    kind = kind_of(path)
    head = f"=== ATTACHED FILE: {path.name} ==="
    if kind == "text":
        return [_text(f"{head}\n{read_text(path)}\n=== END OF {path.name} ===")]
    if kind == "audio":
        return [_text(f"{head}\n{audio_text(path)}\n=== END OF {path.name} ===")]
    if kind == "image":
        return [_text(head), _image(path.read_bytes(), MIME[path.suffix.lower()])]
    if kind == "video":
        frames = video_frames(path)
        times = ", ".join(f"{t:g}" for t, _ in frames)
        return [_text(f"{head}\nThe video itself is not attached. The next {len(frames)} images are still frames "
                      f"taken from it at {times} s, in that order. Its audio was not listened to.")
                ] + [_image(raw, "image/jpeg") for _, raw in frames]
    raise ValueError(f"Chưa hỗ trợ file {path.name}")


def preview(path):
    kind = kind_of(Path(path))
    if kind == "text":
        return read_text(path)
    if kind == "audio":
        return audio_text(path)
    if kind == "video":
        return f"Tool sẽ cắt {VIDEO_FRAMES} ảnh rải đều trong video này để gửi. Âm thanh của video không được gửi."
    if kind == "image":
        return "Ảnh này được gửi nguyên bản."
    return "Tool chưa hỗ trợ loại file này nên không gửi."
