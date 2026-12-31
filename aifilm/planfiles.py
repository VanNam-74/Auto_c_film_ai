import re

ID = re.compile(r"\b[A-Z]+_\d+(?:\.\d+)*[A-Z]?(?:_[A-Z0-9]+)*\b")


def field(block, name):
    m = re.search(rf"(?m)^{re.escape(name)}:[ \t]*(.*)$", block)
    return m[1].strip() if m else ""


def blocks(text, label):
    return re.split(rf"(?m)^{label}:[ \t]*", text)[1:]


def first_id(block):
    m = ID.search(block.split("\n", 1)[0])
    return m[0] if m else block.split("\n", 1)[0].strip()


def inline(text, key):
    m = re.search(rf"{key}=(\[[^\]]*\]|[^;\n]*)", text)
    return ID.findall(m[1]) if m else []


def parse_plan(text):
    shots = []
    for b in blocks(text, "SHOT_ID"):
        frames = [re.split(r"\s*\|\s*", ln)[0].strip() for ln in re.findall(r"(?m)^FRAME:[ \t]*(?![ \t]|NONE\b)(.+)$", b)]
        mp3, mp4 = field(b, "INPUT MP03"), field(b, "INPUT MP04")
        deps = mp3.split("FRAME_DEPENDENCIES=", 1)
        shots.append({
            "id": first_id(b), "frames": frames, "count": field(b, "FRAME_COUNT"),
            "locks": inline(mp3, "REQUIRED_LOCK_IDS") + inline(mp4, "REQUIRED_LOCK_IDS"),
            "refs": inline(mp3, "REQUIRED_CONTINUITY_IDS") + inline(mp4, "REQUIRED_CONTINUITY_IDS")
            + inline(mp4, "REQUIRED_SHOT_FRAMES") + (ID.findall(deps[1]) if len(deps) > 1 else []),
            "has_inputs": bool(mp3 and mp4),
        })
    return shots


def parse_locks(text):
    return [{"id": first_id(b), "deps": ID.findall(field(b, "DEPENDENCY_ASSET_IDS"))} for b in blocks(text, "ASSET_ID")]


def parse_list(text):
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 9 and ID.fullmatch(cells[1]):
            rows.append((cells[1], ID.findall(cells[8])))
    return rows


def looks_like(name, text):
    if name == "SHOT_PLAN.txt":
        return "" if parse_plan(text) else "không có shot nào"
    if name == "ANH_KHOA_LIST.txt":
        return "" if parse_locks(text) else "không có ảnh khóa nào"
    return "" if parse_list(text) else "không có dòng shot nào"


def _some(items):
    items = list(dict.fromkeys(items))
    return ", ".join(items[:8]) + (f" và {len(items) - 8} mục khác" if len(items) > 8 else "")


def check(texts):
    shots = parse_plan(texts["SHOT_PLAN.txt"])
    locks = parse_locks(texts["ANH_KHOA_LIST.txt"])
    rows = parse_list(texts["SHOT_LIST.txt"])
    warn = []
    ids = [s["id"] for s in shots]
    frames = [f for s in shots for f in s["frames"]]
    lock_ids = [k["id"] for k in locks]

    def add(items, text):
        items = list(items)
        if items:
            warn.append(f"{text}: {_some(items)}")

    for what, seq in (("Shot", ids), ("Frame", frames), ("Ảnh khóa", lock_ids)):
        add((x for x in seq if seq.count(x) > 1), f"{what} bị trùng ID")
    add((s["id"] for s in shots if s["count"] != str(len(s["frames"]))), "FRAME_COUNT không khớp số dòng FRAME")
    add((s["id"] for s in shots if not s["frames"]), "Shot chưa có frame nào để tạo ảnh")
    add((s["id"] for s in shots if not s["has_inputs"]), "Shot thiếu INPUT MP03 hoặc INPUT MP04")
    add((x for s in shots for x in s["locks"] if x not in lock_ids), "SHOT_PLAN cần ảnh khóa không có trong ANH_KHOA_LIST")
    add((x for s in shots for x in s["refs"] if x not in frames), "SHOT_PLAN nhắc tới frame không tồn tại")
    add((k["id"] for n, k in enumerate(locks) if any(d not in lock_ids[:n] for d in k["deps"])),
        "Ảnh khóa đứng trước ảnh mà nó phụ thuộc, hoặc phụ thuộc ảnh không tồn tại")
    listed = {r[0]: r[1] for r in rows}
    add((x for x in ids if x not in listed), "Shot có trong SHOT_PLAN nhưng thiếu ở SHOT_LIST")
    add((x for x in listed if x not in ids), "Shot có trong SHOT_LIST nhưng thiếu ở SHOT_PLAN")
    add((s["id"] for s in shots if s["id"] in listed and listed[s["id"]] != s["frames"]), "Danh sách frame khác nhau giữa SHOT_LIST và SHOT_PLAN")
    for name, text in texts.items():
        m = re.search(r"(?m)^STATUS:[ \t]*((?:PARTIAL|BLOCKED|REWORK).*)$", text)
        if m:
            warn.append(f"{name} ghi {m[1][:300]}")
    return {"shots": len(ids), "frames": len(frames), "locks": len(lock_ids)}, warn
