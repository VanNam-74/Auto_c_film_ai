import argparse
import os
import secrets
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

from aifilm import codex_client, config, sources
from aifilm.flow import Flow
from aifilm.runner import Problem, Runner
from aifilm.step2 import LockRunner
from aifilm.step3 import FrameRunner
from aifilm.step4 import VideoRunner

WEB = Path(__file__).parent / "web"
PICK = (
    "import sys,tkinter as t;from tkinter import filedialog as f;sys.stdout.reconfigure(encoding='utf-8');"
    "r=t.Tk();r.withdraw();r.attributes('-topmost',True);"
    "print(f.askdirectory(initialdir=sys.argv[1] or None,title='Chọn folder',parent=r))"
)


def create_app(poll=3.0):
    app = Flask(__name__, static_folder=None)
    token = secrets.token_urlsafe(24)
    runner = Runner(config.load(), poll)
    step2 = LockRunner(runner.settings, poll)
    step3 = FrameRunner(runner.settings, poll)
    step4 = VideoRunner(runner.settings, poll)
    app.runner, app.step2, app.step3, app.step4 = runner, step2, step3, step4
    steps = [runner, step2, step3, step4]
    flow = app.flow = Flow(steps, min(1.0, poll))

    def idle():
        if any(s.busy() for s in steps):
            raise Problem("Tool đang chạy. Hãy dừng trước.")

    @app.before_request
    def guard():
        if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
            abort(403)
        if request.path.startswith("/api/") and not secrets.compare_digest(request.headers.get("X-Token", ""), token):
            abort(403)

    @app.errorhandler(Problem)
    @app.errorhandler(ValueError)
    def problem(e):
        return jsonify(error=str(e)), 400

    @app.get("/")
    def index():
        html = (WEB / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", token)
        return html, 200, {"Cache-Control": "no-store"}

    @app.get("/web/<path:name>")
    def static_file(name):
        return send_from_directory(WEB, name, max_age=0)

    @app.get("/api/state")
    def state():
        s = runner.settings
        return jsonify(flow=flow.view(), run=runner.view(), step2=step2.view(), step3=step3.view(), step4=step4.view(),
                       locks=s["paths"]["locks"], shots=s["paths"]["shots"], video=s["paths"]["video"], project=Path(s["paths"]["root"]).name, plan=s["paths"]["plan"])

    @app.get("/api/settings")
    def get_settings():
        s = {k: v for k, v in runner.settings.items() if k != "picked"}
        return jsonify(settings=s, signed_in=codex_client.signed_in(), efforts=config.EFFORTS, models=config.MODELS,
                       missing=[k for k, v in s["paths"].items() if not Path(v).is_dir()])

    @app.post("/api/settings")
    def post_settings():
        body = request.get_json()
        with flow.lock:
            idle()
            new = config.merge(runner.settings, body)
            config.save(new)
            flow.end()
            for step in steps:
                step.settings = new
                step.open_project()
        return get_settings()

    @app.get("/api/files")
    def files():
        return jsonify(files=runner.files(), folder=runner.settings["paths"]["source"])

    @app.post("/api/files")
    def pick_file():
        if runner.busy():
            raise Problem("Tool đang chạy nên chưa đổi được danh sách gửi.")
        body = request.get_json()
        src = runner.settings["paths"]["source"].lower()
        runner.settings["picked"].setdefault(src, {})[str(body["name"])] = bool(body["send"])
        config.save(runner.settings)
        return files()

    @app.get("/api/preview")
    def preview():
        name = request.args.get("name", "")
        if name not in {f["name"] for f in runner.files()}:
            raise Problem("Không có file này trong folder tài liệu.")
        return jsonify(text=sources.preview(Path(runner.settings["paths"]["source"]) / name))

    @app.get("/api/plan")
    def plan():
        text, note = runner.read_plan(request.args.get("name", ""))
        return jsonify(text=text, note=note)

    @app.get("/api/prepare")
    def prepare():
        return jsonify(runner.prepare())

    @app.post("/api/start")
    def start():
        body = request.get_json()
        n = body.get("step") if body.get("step") in (2, 3, 4) else 1
        with flow.lock:
            idle()
            if n > 1:
                steps[n - 1].start(skip=body.get("skip"))
            else:
                runner.start(archive_ok=bool(body.get("archive")))
            flow.begin(n - 1)
        return state()

    @app.post("/api/stop")
    def stop():
        with flow.lock:
            flow.end()
            for step in steps:
                step.stop()
        return state()

    @app.get("/lock/<asset>", defaults={"step": step2})
    @app.get("/shot/<asset>", defaults={"step": step3})
    def picture(asset, step):
        if not secrets.compare_digest(request.args.get("k", ""), token):
            abort(403)
        path = step.image(asset)
        if not path:
            abort(404)
        return send_from_directory(path.parent, path.name, max_age=3600)

    @app.get("/api/prompt")
    def video_prompt():
        path = step4.image(request.args.get("id", ""))
        return jsonify(text=sources.read_text(path) if path else "")

    def image_step(n):
        if str(n) not in ("2", "3", "4"):
            raise Problem("Bước không hợp lệ.")
        return steps[int(n) - 1]

    @app.get("/api/manual")
    def manual():
        return jsonify(image_step(request.args.get("step")).manual(request.args.get("id", "")))

    @app.post("/api/retry")
    def retry():
        body = request.get_json()
        image_step(body.get("step")).retry(str(body.get("id")))
        return state()

    @app.post("/api/skip")
    def skip():
        with flow.lock:
            runner.skip()
            flow.begin(0)
        return state()

    @app.post("/api/open")
    def open_folder():
        path = Path(runner.settings["paths"].get(request.get_json().get("key"), ""))
        if not path.is_dir():
            raise Problem(f"Folder chưa có: {path}")
        os.startfile(path)
        return jsonify(ok=True)

    @app.post("/api/pick")
    def pick():
        start_at = str(request.get_json().get("start") or "")
        env = {**os.environ, "PYTHONUTF8": "1"}
        r = subprocess.run([sys.executable, "-c", PICK, start_at], capture_output=True, text=True, encoding="utf-8",
                           env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        chosen = r.stdout.strip()
        return jsonify(path=str(Path(chosen)) if chosen else "")

    return app


def main():
    for out in (sys.stdout, sys.stderr):
        if out:
            out.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--poll", type=float, default=3.0, help=argparse.SUPPRESS)
    args = ap.parse_args()
    url = f"http://127.0.0.1:{args.port}/"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            print(f"Tool có vẻ đang chạy sẵn tại {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return
    app = create_app(args.poll)
    print(f"AI Film đang chạy tại {url}\nGiữ cửa sổ này mở khi dùng tool. Đóng cửa sổ để tắt.")
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    app.run("127.0.0.1", args.port, threaded=True)


if __name__ == "__main__":
    main()
