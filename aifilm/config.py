import json
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("AIFILM_DATA") or BASE / "data")

MODELS = {
    "gpt-6.3-astra": "GPT-6.3 Astra: mạnh nhất, tốn hạn mức nhất",
    "gpt-6.2-sol": "GPT-6.2 Sol: cân bằng",
    "gpt-6.1-terra": "GPT-6.1 Terra: đỡ tốn hạn mức hơn",
}
EFFORTS = ["low", "medium", "high", "xhigh"]

MP01_COMMAND = (
    "Execute MP01 using the attached script and Visual Bible. Follow SIMPLE PRODUCTION V3.0. "
    "Deliver the three required planning files. Preserve all fixed story, timing and visual "
    "requirements. Mark unverified timing as PROVISIONAL."
)
MP02_COMMAND = (
    "Execute MP02: create {ASSET_ID}. Use the actual supplied identity and dependency references. Follow SIMPLE "
    "PRODUCTION V3.0 and generate the actual reference image, not a text prompt."
)
MP03_COMMAND = (
    "Execute MP03: create {FRAME_ID}. Use the actual required locked references and continuity images. Follow the exact "
    "frame state, camera and aspect ratio in SHOT_PLAN. Generate one actual independent cinematic image under SIMPLE "
    "PRODUCTION V3.0."
)
MP04_COMMAND = (
    "Execute MP04: create the video prompt for {SHOT_ID}. Use all actual required shot images, locked references and "
    "continuity images, including the next shot's F01 when relevant. Follow SIMPLE PRODUCTION V3.0 with UNIVERSAL VIDEO "
    "PROMPT 3.4 DIRECT CONTINUITY. Return the exact START IMAGE, END IMAGE (or NONE), and one detailed English VIDEO "
    "PROMPT ready for direct generation."
)
PATH_KEYS = ["root", "source", "prompts", "photos", "plan", "locks", "shots", "video"]


def defaults():
    film = Path.home() / "Documents" / "AI FILM"
    root = film / "DU_AN" / "MV_001"
    return {
        "paths": {
            "root": str(root),
            "source": str(root / "00_SOURCE"),
            "prompts": str(film / "WORKFLOW" / "MP_V3_PRODUCTION_EN_PLUS_SOP"),
            "photos": str(root / "00_SOURCE"),
            "plan": str(root / "01_PLAN"),
            "locks": str(root / "02_LOCKS"),
            "shots": str(root / "03_SHOT_IMAGES"),
            "video": str(root / "04_VIDEO_PROMPTS"),
        },
        "flow": "review",
        "note": "",
        "command": MP01_COMMAND,
        "command2": MP02_COMMAND,
        "command3": MP03_COMMAND,
        "command4": MP04_COMMAND,
        "model": "gpt-6.2-sol",
        "effort": "high",
        "retries": 3,
        "picked": {},
    }


def write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def load():
    out = defaults()
    try:
        saved = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for key, value in saved.items():
        if key == "paths":
            out["paths"].update(value)
        elif key in out:
            out[key] = value
    return out


def save(settings):
    write_text(DATA / "settings.json", json.dumps(settings, ensure_ascii=False, indent=2))


def merge(current, new):
    out = json.loads(json.dumps(current))
    for key, value in (new.get("paths") or {}).items():
        if key not in PATH_KEYS:
            continue
        value = str(value).strip().strip('"')
        if not value or not Path(value).is_absolute():
            raise ValueError(f"Đường dẫn chưa đúng: {value or '(trống)'}. Cần đường dẫn đầy đủ, ví dụ C:\\AI FILM.")
        out["paths"][key] = str(Path(value))
    if "flow" in new:
        if new["flow"] not in ("auto", "review"):
            raise ValueError("Cách chạy không hợp lệ.")
        out["flow"] = new["flow"]
    if "note" in new:
        out["note"] = str(new["note"])
    if "command" in new:
        if not str(new["command"]).strip():
            raise ValueError("Câu lệnh MP01 đang trống.")
        out["command"] = str(new["command"]).strip()
    if "command2" in new:
        if "{ASSET_ID}" not in str(new["command2"]):
            raise ValueError("Câu lệnh MP02 phải có {ASSET_ID} để tool thay bằng từng ID.")
        out["command2"] = str(new["command2"]).strip()
    if "command3" in new:
        if "{FRAME_ID}" not in str(new["command3"]):
            raise ValueError("Câu lệnh MP03 phải có {FRAME_ID} để tool thay bằng từng ID.")
        out["command3"] = str(new["command3"]).strip()
    if "command4" in new:
        if "{SHOT_ID}" not in str(new["command4"]):
            raise ValueError("Câu lệnh MP04 phải có {SHOT_ID} để tool thay bằng từng ID.")
        out["command4"] = str(new["command4"]).strip()
    if "model" in new:
        if new["model"] not in MODELS:
            raise ValueError("Model không có trong danh sách.")
        out["model"] = new["model"]
    if "effort" in new:
        if new["effort"] not in EFFORTS:
            raise ValueError("Mức suy luận không hợp lệ.")
        out["effort"] = new["effort"]
    if "retries" in new:
        out["retries"] = max(0, min(5, int(new["retries"])))
    return out
