import base64
import os
import re
import time
from pathlib import Path

from . import codex_client, planfiles, sources
from .codex_client import Stopped, find_image, output_text
from .runner import Problem, Runner, find_prompt

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
LIST = "ANH_KHOA_LIST.txt"


def find_in(folder, name):
    if not planfiles.ID.fullmatch(name):
        return None
    return next((p for e in IMAGE_EXTS if (p := Path(folder) / (name + e)).is_file()), None)


def shape_note(raw, ratio):
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*:\s*(\d+(?:\.\d+)?)", ratio or "")
    w, h = int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    if not m or not h or abs(w / h / (float(m[1]) / float(m[2])) - 1) < 0.02:
        return ""
    return f"ảnh ra {w}×{h}, lệch khổ {m[1]}:{m[2]}"


class LockRunner(Runner):
    STATE, OUT, COMMAND, STEP, WHAT, SOURCE = "step2.json", "locks", "command2", 2, "ảnh khóa", LIST
    EXT = ".png"
    cache = (None, [])

    def fresh(self):
        return {**super().fresh(), "skipped": [], "failed": ""}

    def after_open(self):
        pass

    def records(self):
        path = self.plan_path(self.SOURCE)
        if not path.is_file():
            return []
        key = (str(path), path.stat().st_mtime_ns)
        if self.cache[0] != key:
            self.cache = (key, self.parse(sources.read_text(path)))
        return self.cache[1]

    def parse(self, text):
        out = []
        for b in planfiles.blocks(text, "ASSET_ID"):
            out.append({"id": planfiles.first_id(b), "locks": [], "ratio": "16:9",
                        "deps": planfiles.ID.findall(planfiles.field(b, "DEPENDENCY_ASSET_IDS")),
                        "source": planfiles.field(b, "REQUIRED_SOURCE_ATTACHMENTS")})
        return out

    def image(self, asset):
        return find_in(self.settings["paths"][self.OUT], asset)

    find = image

    def lacking(self, asset):
        return [i for i in dict.fromkeys([*asset["locks"], *asset["deps"]]) if not self.find(i)]

    def references(self, asset):
        return [*self.source_files(asset), *(self.image(d) for d in asset["deps"])]

    def docs(self):
        src = Path(self.settings["paths"]["source"])
        texts = [p for p in sorted(src.iterdir()) if p.is_file() and sources.kind_of(p) == "text"
                 and not re.match(r"MP0\d", p.name, re.I)] if src.is_dir() else []

        def named(pattern):
            return next((p for p in texts if re.search(pattern, p.name, re.I)), None)
        plan = self.plan_path(LIST)
        return [("MP02_Tao_Anh_Khoa.txt", find_prompt(src, "MP02") or find_prompt(self.settings["paths"]["prompts"], "MP02")),
                ("Kịch bản (SCRIPT.txt)", named(r"script|k[iị]ch.?b[aả]n")),
                ("Visual Bible", named("bible")),
                (LIST, plan if plan.is_file() else None)]

    def source_files(self, asset):
        want = asset["source"].strip().strip("[]").strip()
        if not want or re.match(r"NONE\b", want, re.I):
            return []
        found = {}
        for key in ("source", "photos"):
            folder = Path(self.settings["paths"][key])
            for p in folder.iterdir() if folder.is_dir() else []:
                if sources.kind_of(p) in ("image", "video") and p.name.lower() in want.lower():
                    found.setdefault(p.name.lower(), p)
        if not found:
            raise Problem(f"{asset['id']} cần ảnh gốc nhưng không thấy trong folder tài liệu: {want[:300]}")
        return list(found.values())

    def prepare(self):
        problems = [f"Thiếu {label}." for label, path in self.docs() if not path]
        if not codex_client.signed_in():
            problems.append(codex_client.SIGN_IN)
        if not problems and not self.records():
            problems.append(f"{self.SOURCE} không có {self.WHAT} nào để tạo.")
        return {"problems": problems}

    def manual(self, name):
        asset = next((a for a in self.records() if a["id"] == name), None)
        if not asset:
            raise Problem(f"Không có {name} trong {self.SOURCE}.")
        note = ""
        try:
            refs = [p for p in self.references(asset) if p]
        except Problem as e:
            refs, note = [], str(e)
        why = self.st.get("why", {}).get(name, "")
        if not why:
            heads = tuple(f"Lỗi: {i}:" for i in (name, asset.get("shot", name)))
            why = next((e["text"][5:] for e in self.st["log"] if e["text"].startswith(heads)), "")
        return {"id": name, "command": self.command(self.settings, asset), "why": why or note, "missing": self.lacking(asset),
                "files": [{"name": p.name, "folder": p.parent.name} for p in [*(p for _, p in self.docs() if p), *refs]],
                "save": str(Path(self.settings["paths"][self.OUT]) / (name + self.EXT)), "skipped": name in self.st["skipped"]}

    def command(self, cfg, asset):
        ids = {"SHOT": asset.get("shot", asset["id"])}
        return re.sub(r"\{(ASSET|FRAME|SHOT)_ID\}", lambda m: ids.get(m[1], asset["id"]), cfg[self.COMMAND])

    def retry(self, name):
        with self.lock:
            if self.busy():
                raise Problem("Hãy dừng trước khi cho làm lại.")
            self.set(skipped=[i for i in self.st["skipped"] if i != name])
            self.log(f"{name} sẽ được tool làm lại ở lần chạy tới")

    def start(self, skip=None, keep=False):
        with self.lock:
            if self.busy():
                raise Problem(f"Bước {self.STEP} đang chạy.")
            problems = self.prepare()["problems"]
            if problems:
                raise Problem(" ".join(problems))
            skipped = self.st["skipped"] if keep or self.st["status"] in ("error", "stopped") else []
            if skip:
                skipped = [*skipped, skip]
                self.st["why"] = {**self.st.get("why", {}), skip: self.st["error"]}
            self.st.update(status="running", stage=0, file="", error="", skipped=skipped, since=time.time())
            self.stop_flag.clear()
            self.log(f"Bỏ qua {skip}, làm {self.WHAT} tiếp theo" if skip else f"Chạy bước {self.STEP}")
            self.launch(None, None)

    def _next(self):
        for a in self.records():
            if a["id"] not in self.st["skipped"] and not self.image(a["id"]) and not self.lacking(a):
                return a
        return None

    def _work(self, cfg, files, prompt, api):
        while asset := self._next():
            if self.stop_flag.is_set():
                raise Stopped
            self.set(file=asset["id"], failed=asset["id"], stage=0, since=time.time())
            self._make(cfg, api, asset)
        missing = [a for a in self.records() if not self.image(a["id"])]
        if missing:
            self.set(status="manual", file="")
            self.log("Đã chạy hết danh sách, còn thiếu: " + ", ".join(a["id"] for a in missing))
        else:
            self.set(status="done", file="", stage=4)
            self.log(f"Xong bước {self.STEP}, đã đủ {self.WHAT}")

    def parts(self, cfg, asset):
        parts = []
        for _, path in self.docs():
            parts += sources.to_parts(path)
        for path in self.references(asset):
            parts += sources.to_parts(path)
        parts.append({"type": "input_text", "text": self.command(cfg, asset)})
        return parts

    def _make(self, cfg, api, asset):
        payload = {
            "model": cfg["model"], "reasoning": {"effort": cfg["effort"]},
            "input": [{"role": "user", "content": self.parts(cfg, asset)}],
            "tools": [{"type": "image_generation"}],
        }
        res = self._send(api, cfg, payload)
        data, text = find_image(res), output_text(res).strip()
        if not data:
            raise Problem(f"{asset['id']}: ChatGPT không tạo ảnh. {text[:800]}")
        raw = base64.b64decode(data)
        if not raw.startswith(b"\x89PNG"):
            raise Problem(f"{asset['id']}: dữ liệu ảnh nhận về bị hỏng.")
        self.set(stage=3)
        self._store(cfg, asset["id"], raw)
        odd = shape_note(raw, asset["ratio"])
        if odd:
            self.log(f"{asset['id']}: {odd}")
        if re.search(r"STATUS:\W*REWORK_REQUIRED", text):
            note = re.search(r"EXCEPTION:\W*(.+)", text)
            self.log(f"{asset['id']}: ChatGPT ghi cần làm lại. {note[1][:300] if note else ''}")

    def _store(self, cfg, asset, raw):
        path = Path(cfg["paths"][self.OUT]) / (asset + self.EXT)
        if self.image(asset):
            path = Path(cfg["paths"]["root"]) / "_ARCHIVE" / f"{asset}_{time.strftime('%Y%m%d_%H%M%S')}{self.EXT}"
            self.log(f"{asset} đã có file bạn tự lưu, bản của tool để ở _ARCHIVE")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, path)
        self.log(f"Đã lưu {path.name}")

    def view(self):
        with self.lock:
            items = []
            for a in self.records():
                p = self.image(a["id"])
                items.append({"id": a["id"], "file": p.name if p else "", "at": p.stat().st_mtime if p else 0,
                              "wait": self.lacking(a), "skipped": a["id"] in self.st["skipped"]})
            full = bool(items) and all(i["file"] for i in items)
            if not self.busy():
                if full and self.st["status"] != "done":
                    self.set(status="done", error="", file="")
                elif not full and self.st["status"] == "done":
                    self.set(status="idle")
            return {**self.st, "now": time.time(), "busy": self.busy(), "items": items,
                    "stopping": self.busy() and self.stop_flag.is_set(),
                    "docs": [{"name": path.name if path else label, "ok": bool(path)} for label, path in self.docs()]}
