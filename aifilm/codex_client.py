import base64
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import config

HERE = config.BASE
CODEX = ["node", str(HERE / "node_modules" / "@openai" / "codex" / "bin" / "codex.js")]
HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FLAGS = ["--json", "--skip-git-repo-check", "--sandbox", "read-only", "--web-search", "disabled",
         "--disable", "shell_tool", "--disable", "apps", "--disable", "browser_use", "--disable", "computer_use"]


class ApiError(Exception):
    def __init__(self, message, retry=False, lost_chat=False):
        super().__init__(message)
        self.retry = retry
        self.lost_chat = lost_chat


class Stopped(Exception):
    pass


SIGN_IN = "Chưa đăng nhập ChatGPT. Chạy 'Dang nhap ChatGPT.bat' rồi thử lại."


def env():
    out = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
    out["CODEX_HOME"] = str(HERE / "home")
    return out


MAX_IMAGES = 5


def fit_images(images):
    extra = max(0, len(images) - MAX_IMAGES)
    if extra * 2 > len(images):
        raise ApiError(f"Cần {len(images)} ảnh tham chiếu, Codex chỉ nhận {MAX_IMAGES} nên không ghép vừa.")
    files, labels = [], []
    for i in range(extra):
        import imageio_ffmpeg
        a, b = images[2 * i], images[2 * i + 1]
        out = a.with_name(f"pair_{i + 1}.png")
        r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-i", str(a), "-i", str(b), "-filter_complex",
                            "[1:v][0:v]scale2ref=w=oh*mdar:h=ih[b][a];[a][b]hstack", "-frames:v", "1", str(out)],
                           capture_output=True, creationflags=HIDE, timeout=60)
        if r.returncode or not out.is_file():
            raise ApiError("Không ghép được ảnh tham chiếu: " + r.stderr.decode("utf-8", "replace")[-200:])
        files.append(out)
        labels += [f"[Attached image {len(files)}, left half]", f"[Attached image {len(files)}, right half]"]
    for p in images[2 * extra:]:
        files.append(p)
        labels.append(f"[Attached image {len(files)}]")
    return files, labels


def signed_in():
    try:
        r = subprocess.run([*CODEX, "login", "status"], capture_output=True, text=True, encoding="utf-8", env=env(),
                           creationflags=HIDE, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "chatgpt" in (r.stdout + r.stderr).lower()


def explain(message):
    low = message.lower()
    if "usage limit" in low or "rate limit" in low or "quota" in low:
        return ApiError(f"Gói ChatGPT đã hết hạn mức lúc này. Chờ hạn mức được làm mới rồi bấm Thử lại. ({message[:300]})")
    if "401" in low or "not logged in" in low or "unauthorized" in low or "sign in" in low or "log in" in low:
        return ApiError("Chưa đăng nhập ChatGPT hoặc phiên đăng nhập đã hết hạn. Chạy lại 'Dang nhap ChatGPT.bat'.")
    if "no rollout" in low or "session not found" in low or "thread not found" in low:
        return ApiError("Phiên Codex trước không còn.", lost_chat=True)
    return ApiError(f"Codex báo lỗi: {message[:500]}", retry="disconnected" in low or "timed out" in low or "network" in low)


def newest_image(thread, since):
    found = [p for p in (HERE / "home" / "generated_images").rglob("*.png") if thread in str(p) and p.stat().st_mtime >= since - 1]
    return max(found, key=lambda p: p.stat().st_mtime, default=None)


class CodexClient:
    def __init__(self):
        self.command = CODEX

    def ask(self, payload, stopping, started=lambda rid: None):
        drawing = bool(payload.get("tools"))
        (HERE / "work").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            texts, images = [], []
            for part in payload["input"][0]["content"]:
                if part["type"] == "input_text":
                    texts.append(part["text"])
                else:
                    head, data = part["image_url"].split(",", 1)
                    images.append(Path(tmp, f"image_{len(images) + 1}.{head.split('/')[1].split(';')[0]}"))
                    images[-1].write_bytes(base64.b64decode(data))
                    texts.append(images[-1])
            files, labels = fit_images(images) if drawing else (images, [f"[Attached image {i + 1}]" for i in range(len(images))])
            names = dict(zip(images, labels))
            prompt = "\n\n".join(names.get(t, t) for t in texts)
            cmd = [*self.command, "exec", *FLAGS, "-C", str(HERE / "work"), "-m", payload["model"],
                   "--effort", payload["reasoning"]["effort"]]
            old = payload.get("previous_response_id")
            if old:
                cmd += ["resume", old]
            else:
                cmd.append("--no-subagents")
            for p in files:
                cmd += ["--image", str(p)]
            begun = time.time()
            res = self._run([*cmd, "-"], prompt, stopping, started)
            if drawing:
                image = newest_image(res["id"], begun)
                if image:
                    res["output"].append({"type": "image_generation_call", "result": base64.b64encode(image.read_bytes()).decode()})
            return res

    def _run(self, cmd, prompt, stopping, started):
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding="utf-8", errors="replace", env=env(), creationflags=HIDE)
        got = {"thread": "", "text": "", "error": "", "done": False, "usage": {}}
        noise = []

        def feed():
            try:
                p.stdin.write(prompt)
                p.stdin.close()
            except OSError:
                pass

        def read():
            for line in p.stdout:
                try:
                    e = json.loads(line)
                except ValueError:
                    noise.append(line)
                    continue
                kind, item = e.get("type"), e.get("item") or {}
                if kind == "thread.started":
                    got["thread"] = e.get("thread_id", "")
                    started(got["thread"])
                elif kind == "item.completed" and item.get("type") == "agent_message":
                    got["text"] = item.get("text", "")
                elif kind == "turn.completed":
                    got.update(done=True, usage=e.get("usage") or {})
                elif kind == "turn.failed":
                    got["error"] = str((e.get("error") or {}).get("message") or e)
                elif kind == "error" and not got["error"]:
                    got["error"] = str(e.get("message") or e)
        threads = [threading.Thread(target=f, daemon=True) for f in (feed, read, lambda: noise.extend(p.stderr))]
        for t in threads:
            t.start()
        while p.poll() is None:
            if stopping():
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=HIDE)
                p.wait(10)
                raise Stopped
            try:
                p.wait(0.2)
            except subprocess.TimeoutExpired:
                pass
        for t in threads:
            t.join(10)
        if not got["done"]:
            raise explain(got["error"] or "".join(noise)[-800:].strip() or f"dừng đột ngột, mã {p.returncode}")
        self.last_usage = got["usage"]
        return {"id": got["thread"], "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": got["text"]}]}]}


def find_image(res):
    found = [i.get("result") for i in res.get("output") or [] if i.get("type") == "image_generation_call" and i.get("result")]
    return found[-1] if found else ""


def output_text(res):
    parts = []
    for item in res.get("output") or []:
        for c in item.get("content") or [] if item.get("type") == "message" else []:
            if c.get("type") == "refusal":
                raise ApiError("ChatGPT từ chối yêu cầu: " + str(c.get("refusal"))[:300])
            if c.get("type") == "output_text":
                parts.append(c.get("text", ""))
    return "".join(parts)
