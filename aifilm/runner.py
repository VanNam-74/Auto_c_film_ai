import hashlib
import json
import re
import shutil
import threading
import time
from pathlib import Path

from . import codex_client, config, planfiles, sources
from .codex_client import ApiError, Stopped, output_text

ORDER = ["SHOT_PLAN.txt", "ANH_KHOA_LIST.txt", "SHOT_LIST.txt"]
END = "END_OF_FILE"
RULES = (
    "Reply with only the complete plain-text content of {name}, starting at its PROJECT: line: no code fence, no "
    "commentary. Write every record in full; never abbreviate or write 'same as above'. After the last line of the "
    f"file, write {END} alone on its own line. If the job is BLOCKED under the contract, reply only with "
    "STATUS: BLOCKED and the exact missing or conflicting input."
)
FIRST = (
    "\n\nDELIVERY: this interface cannot attach files, so deliver the three files as plain text, one per reply, in "
    "this order: SHOT_PLAN.txt, ANH_KHOA_LIST.txt, SHOT_LIST.txt. Plan all three together now so that they agree. "
)
MORE = (
    "{name} was cut off. The last complete line received was:\n{line}\nContinue with the line right after it, do not "
    f"repeat anything already sent, and write {END} alone on its own line after the last line of the file. If the file "
    f"was already complete, reply only {END}."
)


class Problem(Exception):
    pass


def find_prompt(folder, step="MP01"):
    folder = Path(folder)
    found = sorted(folder.glob(step + "*.txt")) if folder.is_dir() else []
    return found[0] if found else None


def clean(text):
    text = text.replace("\r\n", "\n").strip("\n")
    m = re.match(r"```[^\n]*\n", text)
    if m:
        text = re.sub(r"\n?```\s*$", "", text[m.end():])
    done = re.search(rf"(?m)^[ \t`]*{END}[ \t`]*$", text)
    return (text[:done.start()].rstrip() if done else text), bool(done)


class Runner:
    STATE = "run.json"

    def __init__(self, settings, poll=3.0):
        self.settings, self.poll = settings, poll
        self.lock = threading.RLock()
        self.stop_flag = threading.Event()
        self.thread = None
        self.open_project()

    def fresh(self):
        return {"status": "idle", "stage": 0, "file": "", "done": [], "last_id": "", "sig": "", "error": "",
                "warnings": [], "summary": None, "log": [],
                "since": 0, "skip_at": 0}

    def open_project(self):
        root = self.settings["paths"]["plan"].lower()
        self.dir = config.DATA / "runs" / hashlib.sha256(root.encode()).hexdigest()[:16]
        self.st = self.fresh()
        try:
            self.st.update(json.loads((self.dir / self.STATE).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        if self.st["status"] == "running":
            self.st.update(status="stopped", file="")
            self.log("Tool đã tắt khi đang chạy. Bấm Tiếp tục để làm nốt.")
        self.after_open()

    def after_open(self):
        if self.st["status"] in ("idle", "done"):
            self.read_folder()
        self.seen = self.stamps()

    def save(self):
        config.write_text(self.dir / self.STATE, json.dumps(self.st, ensure_ascii=False))

    def log(self, text):
        with self.lock:
            self.st["log"] = [{"at": time.time(), "text": text}, *self.st["log"]][:60]
            self.save()

    def set(self, **kw):
        with self.lock:
            self.st.update(kw)
            self.save()

    def busy(self):
        return self.st["status"] == "running"

    def plan_path(self, name):
        return Path(self.settings["paths"]["plan"]) / name

    def staged(self, name):
        return self.dir / name

    def existing(self):
        return [n for n in sources.PLAN_NAMES if self.plan_path(n).is_file()]

    def read_folder(self):
        have = self.existing()
        if len(have) < 3:
            if self.st["status"] == "done":
                self.st.update(status="idle", summary=None, warnings=[], done=[])
            return False
        try:
            texts = {n: sources.read_text(self.plan_path(n)) for n in ORDER}
        except OSError:
            return False
        bad = [f"{n}: {why}" for n in ORDER if (why := planfiles.looks_like(n, texts[n]))]
        summary, warn = planfiles.check(texts)
        self.st.update(status="done", summary=summary, warnings=[*bad, *warn], error="", file="", done=[])
        return True

    def stamps(self):
        return [[n, self.plan_path(n).stat().st_mtime] for n in self.existing()]

    def refresh(self):
        with self.lock:
            if self.st["status"] not in ("idle", "done", "manual"):
                return
            try:
                now = self.stamps()
            except OSError:
                return
            if now == self.seen or any(time.time() - t < 2 for _, t in now):
                return
            self.seen = now
            if self.st["status"] == "manual" and not any(t > self.st["skip_at"] for _, t in now):
                return
            was = self.st["status"]
            if self.read_folder():
                self.log("Đã nhận 3 file bạn tự lưu trong 01_PLAN." if was == "manual" else "Đã đọc lại 3 file trong 01_PLAN.")

    def files(self):
        src = self.settings["paths"]["source"]
        return sources.list_files(src, self.settings["picked"].get(src.lower(), {}))

    def signature(self, files, prompt):
        s = self.settings
        src = Path(s["paths"]["source"])
        bits = [(f["name"], f["size"], (src / f["name"]).stat().st_mtime_ns) for f in files]
        raw = json.dumps([bits, prompt.stat().st_mtime_ns, s["note"], s["command"], s["model"], s["effort"]])
        return hashlib.sha256(raw.encode()).hexdigest()

    def prepare(self):
        s = self.settings
        problems, notes = [], []
        src = Path(s["paths"]["source"])
        if not src.is_dir():
            problems.append(f"Không thấy folder tài liệu: {src}")
        files = [f for f in self.files() if f["send"]]
        prompt = find_prompt(s["paths"]["prompts"])
        if not prompt:
            problems.append(f"Không thấy file MP01…txt trong: {s['paths']['prompts'] or '(chưa chọn folder prompt)'}")
        if not codex_client.signed_in():
            problems.append(codex_client.SIGN_IN)
        if src.is_dir() and not any(f["kind"] == "text" for f in files):
            problems.append("Chưa chọn kịch bản hoặc Visual Bible nào để gửi.")
        names = " ".join(f["name"].lower() for f in files if f["kind"] == "text")
        if files and not re.search(r"script|k[iị]ch.?b[aả]n", names):
            notes.append("Không thấy file nào có tên giống kịch bản.")
        if files and "bible" not in names:
            notes.append("Không thấy file nào có tên giống Visual Bible.")
        resume = []
        if prompt and files:
            sig = self.signature(files, prompt)
            if sig == self.st["sig"] and self.st["last_id"]:
                resume = [n for n in self.st["done"] if self.staged(n).is_file()]
        return {"problems": problems, "notes": notes, "files": files, "prompt": prompt.name if prompt else "",
                "existing": self.existing(), "resume": resume, "model": s["model"], "note": s["note"]}

    def start(self, archive_ok=False):
        with self.lock:
            if self.busy():
                raise Problem("Bước 1 đang chạy.")
            info = self.prepare()
            if info["problems"]:
                raise Problem(" ".join(info["problems"]))
            if info["existing"] and not archive_ok:
                raise Problem("01_PLAN đã có file. Cần bạn đồng ý chuyển bản cũ vào _ARCHIVE.")
            files, prompt = info["files"], find_prompt(self.settings["paths"]["prompts"])
            if not info["resume"]:
                for n in ORDER:
                    self.staged(n).unlink(missing_ok=True)
                self.st.update(last_id="")
            self.st.update(status="running", stage=0, file="", done=info["resume"], error="", warnings=[], summary=None,
                           sig=self.signature(files, prompt), since=time.time())
            self.stop_flag.clear()
            self.log("Tiếp tục bước 1" if info["resume"] else "Bắt đầu bước 1")
            self.launch(files, prompt)

    def launch(self, files, prompt):
        cfg = json.loads(json.dumps(self.settings))
        self.thread = threading.Thread(target=self._run, args=(cfg, files, prompt), daemon=True)
        self.thread.start()

    def stop(self):
        if self.busy():
            self.stop_flag.set()

    def skip(self):
        with self.lock:
            if self.busy():
                raise Problem("Hãy dừng trước khi bỏ qua.")
            self.st.update(status="manual", skip_at=time.time(), error="", file="")
            self.log("Bỏ qua bước 1, chờ bạn tự lưu 3 file vào 01_PLAN.")

    def _run(self, cfg, files, prompt):
        try:
            self._work(cfg, files, prompt, codex_client.CodexClient())
        except Stopped:
            self.set(status="stopped", file="")
            self.log("Đã dừng. File làm xong vẫn được giữ, bấm Tiếp tục để làm nốt.")
        except (ApiError, Problem) as e:
            if getattr(e, "lost_chat", False):
                self.set(last_id="", done=[])
                e = f"{e} Lần chạy sau sẽ làm lại từ đầu."
            self.set(status="error", error=str(e), file="")
            self.log(f"Lỗi: {e}")
        except Exception as e:
            self.set(status="error", error=f"Lỗi không ngờ tới: {type(e).__name__}: {e}", file="")
            self.log(self.st["error"])

    def _work(self, cfg, files, prompt, api):
        opening = None
        for name in ORDER:
            if name in self.st["done"]:
                continue
            self.set(file=name, stage=0, since=time.time())
            rules = RULES.format(name=name)
            if self.st["last_id"]:
                content = [{"type": "input_text", "text": f"Now deliver {name}, fully consistent with the files already delivered. {rules}"}]
            else:
                if opening is None:
                    opening = self._opening(cfg, files, prompt)
                content = opening + [{"type": "input_text", "text": self._command(cfg) + FIRST + rules}]
            text = self._get_file(api, cfg, name, content)
            why = planfiles.looks_like(name, text)
            if why:
                raise Problem(f"{name} ChatGPT trả về không đúng mẫu ({why}). Bấm Thử lại, hoặc bỏ qua để tự làm.")
            config.write_text(self.staged(name), text + "\n")
            self.set(done=[*self.st["done"], name])
            self.log(f"Đã nhận {name} ({len(text):,} ký tự)".replace(",", "."))
        self.set(stage=3, file="")
        texts = {n: self.staged(n).read_text(encoding="utf-8") for n in ORDER}
        summary, warn = planfiles.check(texts)
        if self.stop_flag.is_set():
            raise Stopped
        self._publish(cfg)
        self.seen = self.stamps()
        self.set(status="done", stage=4, summary=summary, warnings=warn, done=[], last_id="", sig="")
        self.log(f"Xong bước 1: {summary['shots']} shot, {summary['frames']} frame, {summary['locks']} ảnh khóa"
                 + (f", {len(warn)} cảnh báo" if warn else ""))

    @staticmethod
    def _command(cfg):
        note = cfg["note"].strip()
        return cfg["command"] + (f"\n\nUser notes:\n{note}" if note else "")

    def _opening(self, cfg, files, prompt):
        parts = sources.to_parts(prompt)
        for f in files:
            if self.stop_flag.is_set():
                raise Stopped
            parts += sources.to_parts(Path(cfg["paths"]["source"]) / f["name"])
        return parts

    def _get_file(self, api, cfg, name, content):
        got = ""
        for _ in range(6):
            res = self._ask(api, cfg, content)
            text, ended = clean(output_text(res))
            if re.match(r"\s*STATUS:\s*BLOCKED", text):
                self.set(last_id="", done=[])
                raise Problem("ChatGPT báo BLOCKED: " + text.strip()[:800])
            got = f"{got}\n{text}".strip("\n") if got else text
            self.set(last_id=res["id"])
            if ended:
                return got
            if res.get("status") == "incomplete" and "\n" in got:
                got = got.rsplit("\n", 1)[0]
            if not got:
                raise Problem(f"ChatGPT không trả về nội dung cho {name}.")
            self.log(f"{name} chưa hết, đang xin phần tiếp theo")
            content = [{"type": "input_text", "text": MORE.format(name=name, line=got.rsplit("\n", 1)[-1])}]
        raise Problem(f"{name} vẫn chưa trọn vẹn sau nhiều lần xin tiếp.")

    def _ask(self, api, cfg, content):
        payload = {"model": cfg["model"], "reasoning": {"effort": cfg["effort"]}, "max_output_tokens": 128_000,
                   "input": [{"role": "user", "content": content}]}
        if self.st["last_id"]:
            payload["previous_response_id"] = self.st["last_id"]
        return self._send(api, cfg, payload)

    def _send(self, api, cfg, payload):
        tries = cfg["retries"] + 1
        for n in range(1, tries + 1):
            try:
                self.set(stage=1)
                res = api.ask(payload, self.stop_flag.is_set, lambda rid: self.set(stage=2, since=time.time()))
                status = res.get("status")
                reason = (res.get("incomplete_details") or {}).get("reason")
                if status == "completed" or (status == "incomplete" and reason == "max_output_tokens"):
                    return res
                err = res.get("error") or {}
                blocked = "moderation" in str(err.get("code")) or reason == "content_filter"
                raise ApiError(("ChatGPT chặn vì bộ lọc nội dung: " if blocked else "ChatGPT dừng giữa chừng: ")
                               + str(err.get("message") or reason or status), retry=not blocked)
            except ApiError as e:
                if not e.retry or n == tries:
                    raise
                self.log(f"{e} Thử lại lần {n}/{tries - 1}.")
                if self.stop_flag.wait(min(60, self.poll * 2 ** n)):
                    raise Stopped from None

    def _publish(self, cfg):
        plan = Path(cfg["paths"]["plan"])
        plan.mkdir(parents=True, exist_ok=True)
        old = [plan / n for n in sources.PLAN_NAMES if (plan / n).exists()]
        if old:
            box = Path(cfg["paths"]["root"]) / "_ARCHIVE" / time.strftime("01_PLAN_%Y%m%d_%H%M%S")
            box.mkdir(parents=True)
            for p in old:
                shutil.move(str(p), str(box / p.name))
            self.log(f"Đã chuyển {len(old)} file cũ vào _ARCHIVE\\{box.name}")
        for n in ORDER:
            shutil.copyfile(self.staged(n), plan / n)

    def view(self):
        self.refresh()
        with self.lock:
            return {**self.st, "now": time.time(), "busy": self.busy(), "stopping": self.busy() and self.stop_flag.is_set(),
                    "existing": self.existing(), "seen": self.seen, "staged": [n for n in ORDER if self.staged(n).is_file()]}

    def read_plan(self, name):
        if name not in ORDER:
            raise Problem("Không có file này.")
        if self.st["status"] != "done" and self.staged(name).is_file():
            return self.staged(name).read_text(encoding="utf-8"), "Bản vừa nhận, chưa lưu vào 01_PLAN"
        if self.plan_path(name).is_file():
            return sources.read_text(self.plan_path(name)), "Bản cũ trong 01_PLAN" if self.busy() else "Đang có trong 01_PLAN"
        return "", "Chưa có file"
