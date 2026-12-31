import base64
import re
import time
from pathlib import Path

import pytest
from test_step1 import GOOD, make
from fake_chatgpt import picture
import app as web
from aifilm import config

BLOCK = {"text": "STATUS: BLOCKED"}


@pytest.fixture
def tool(make, tmp_path):
    def go(script, flow, delay=0.0):
        r, fake = make(script, delay)
        for n in "234":
            Path(r.settings["paths"]["prompts"], f"MP0{n}_x.txt").write_text(f"MP0{n} VIDEO PROMPT 3.4", encoding="utf-8")
        out = {k: str(tmp_path / "O rieng" / k) for k in ("plan", "locks", "shots", "video")}
        config.save(r.settings)
        app = web.create_app(poll=0.02)
        c = app.test_client()
        token = re.search(r'name="?token"? content="([^"]+)"', c.get("/").text)[1]

        def call(path, body=None):
            f = c.post if body is not None else c.get
            res = f("/api/" + path, json=body, headers={"X-Token": token}) if body is not None else f("/api/" + path, headers={"X-Token": token})
            assert res.status_code == 200, res.json
            return res.json
        call("settings", {"paths": out, "flow": flow})

        def until(ok, secs=10):
            end = time.time() + secs
            while time.time() < end:
                s = call("state")
                if ok(s):
                    return s
                time.sleep(0.02)
            raise AssertionError({k: (s[k]["status"], s[k]["error"]) for k in ("run", "step2", "step3", "step4")} | s["flow"])
        return call, until, fake, {k: Path(v) for k, v in out.items()}
    return go


def finished(s):
    return s["step4"]["status"] == "done" and not s["flow"]["on"]


def test_auto_runs_all_four(tool):
    call, until, fake, out = tool(GOOD, "auto")
    call("start", {"archive": True})
    until(finished)
    assert [sorted(p.name for p in d.iterdir()) for d in out.values()] == [
        ["ANH_KHOA_LIST.txt", "SHOT_LIST.txt", "SHOT_PLAN.txt"], ["CHAR_001.png"],
        ["SHOT_001.1_F01.png", "SHOT_001_F01.png"], ["SHOT_001.1_F01.txt", "SHOT_001_F01.txt"]]


def test_review_waits_after_each_step(tool):
    call, until, fake, out = tool(GOOD, "review")
    call("start", {"archive": True})
    for n in (2, 3, 4):
        until(lambda s: s["run" if n == 2 else f"step{n - 1}"]["status"] == "done")
        time.sleep(0.2)
        s = call("state")
        assert s[f"step{n}"]["status"] == "idle" and not s["flow"]["on"]
        call("start", {"step": n})
    until(finished)


def test_error_skip_then_own_file_continues(tool):
    call, until, fake, out = tool([*GOOD, BLOCK], "auto")
    call("start", {"archive": True})
    s = until(lambda s: s["step2"]["status"] == "error")
    assert s["step2"]["failed"] == "CHAR_001"
    call("start", {"step": 2, "skip": "CHAR_001"})
    until(lambda s: s["step2"]["status"] == "manual")
    time.sleep(0.2)
    assert call("state")["step3"]["status"] == "idle"
    out["locks"].mkdir(parents=True, exist_ok=True)
    (out["locks"] / "CHAR_001.png").write_bytes(base64.b64decode(picture("mine")))
    until(finished)


def test_step1_skip_then_own_files_continues(tool):
    call, until, fake, out = tool([BLOCK["text"]], "auto")
    call("start", {"archive": True})
    until(lambda s: s["run"]["status"] == "error")
    call("skip", {})
    out["plan"].mkdir(parents=True, exist_ok=True)
    for n, t in zip(("SHOT_PLAN.txt", "ANH_KHOA_LIST.txt", "SHOT_LIST.txt"), GOOD):
        (out["plan"] / n).write_text(t.replace("\nEND_OF_FILE", ""), encoding="utf-8")
    until(finished, 15)


def test_stop_replace_and_continue(tool):
    call, until, fake, out = tool(GOOD, "auto", delay=0.25)
    call("start", {"archive": True})
    until(lambda s: s["step3"]["busy"])
    call("stop", {})
    s = until(lambda s: s["step3"]["status"] == "stopped")
    count = len(fake.requests)
    time.sleep(0.4)
    assert len(fake.requests) == count and not s["flow"]["on"]
    mine = picture("lưu đè bằng tay")
    (out["locks"] / "CHAR_001.png").write_bytes(base64.b64decode(mine))
    call("start", {"step": 3})
    until(finished)
    urls = [p["image_url"] for q in fake.requests[count:] for p in q["input"][0]["content"] if p["type"] == "input_image"]
    assert sum(u.endswith(mine) for u in urls) >= 4


def test_auto_pauses_when_old_results_exist(tool):
    call, until, fake, out = tool(GOOD, "auto")
    out["locks"].mkdir(parents=True)
    (out["locks"] / "CHAR_001.png").write_bytes(base64.b64decode(picture("old")))
    call("start", {"archive": True})
    s = until(lambda s: s["flow"]["notice"])
    assert "bước 2: 1 file" in s["flow"]["notice"] and s["step3"]["status"] == "idle"
    call("start", {"step": 3})
    until(finished)


def test_manual_info_and_retry(tool):
    call, until, fake, out = tool([*GOOD, BLOCK], "review")
    call("start", {"archive": True})
    until(lambda s: s["run"]["status"] == "done")
    call("start", {"step": 2})
    until(lambda s: s["step2"]["status"] == "error")
    call("start", {"step": 2, "skip": "CHAR_001"})
    until(lambda s: s["step2"]["status"] == "manual")
    m = call("manual?step=2&id=CHAR_001")
    assert m["command"] == config.MP02_COMMAND.replace("{ASSET_ID}", "CHAR_001") and "BLOCKED" in m["why"] and m["skipped"]
    assert m["save"] == str(out["locks"] / "CHAR_001.png")
    assert [f["name"] for f in m["files"]] == ["MP02_x.txt", "SCRIPT.txt", "VISUAL_BIBLE.txt", "ANH_KHOA_LIST.txt"]
    four = call("manual?step=4&id=SHOT_001_F01")
    assert "for SHOT_001." in four["command"] and four["save"].endswith("SHOT_001_F01.txt") and four["missing"]
    assert call("retry", {"step": 2, "id": "CHAR_001"})["step2"]["skipped"] == []
    call("start", {"step": 2})
    until(lambda s: s["step2"]["status"] == "done")
