import base64
from pathlib import Path

import pytest
from test_step1 import make, wait
from fake_chatgpt import picture
from aifilm import config
from aifilm.step2 import shape_note
from aifilm.step3 import FrameRunner

PLAN = """PROJECT: T

SHOT_ID: SHOT_001
ASPECT_RATIO: 16:9
FRAME: SHOT_001_F01 | START | 0 | SHOT_001_F01 | GENERATE | NONE | a | b | NONE
FRAME: SHOT_001_F02 | END | 4 | SHOT_001_F02 | GENERATE | NONE | a | b | [SHOT_001_F01]
INPUT MP03: REQUIRED_LOCK_IDS=[CHAR_001, PROP_001] ; REQUIRED_CONTINUITY_IDS=NONE ; FRAME_DEPENDENCIES=[SHOT_001_F01: NONE; SHOT_001_F02: [SHOT_001_F01]]
INPUT MP04: NONE

SHOT_ID: SHOT_002A
ASPECT_RATIO: 16:9
FRAME: SHOT_002A_F01 | START | 0 | SHOT_002A_F01 | GENERATE | NONE | a | b | NONE
INPUT MP03: REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=[SHOT_001_F02] ; FRAME_DEPENDENCIES=[SHOT_002A_F01: NONE]
INPUT MP04: NONE
"""


@pytest.fixture
def three(make):
    def go(script=(), locks=("CHAR_001", "PROP_001")):
        r, fake = make([])
        s, root = r.settings, Path(r.settings["paths"]["root"])
        s["paths"].update(locks=str(root / "02_LOCKS"), shots=str(root / "03_SHOT_IMAGES"))
        Path(s["paths"]["source"], "MP03_x.txt").write_text("MP03 CONTRACT", encoding="utf-8")
        for d in ("01_PLAN", "02_LOCKS"):
            (root / d).mkdir()
        for n, t in (("SHOT_PLAN.txt", PLAN), ("SHOT_LIST.txt", "THE SHOT LIST"), ("ANH_KHOA_LIST.txt", "THE LOCK LIST")):
            r.plan_path(n).write_text(t, encoding="utf-8")
        for n in locks:
            (root / "02_LOCKS" / f"{n}.png").write_bytes(base64.b64decode(picture(n)))
        fake.script = list(script)
        return FrameRunner(s, poll=0.02), fake
    return go


def names(req):
    return [p["text"].split(": ")[1].split(".png")[0] for p in req["input"][0]["content"] if p.get("text", "").startswith("=== ATTACHED FILE") and ".png" in p["text"][:60]]


def test_sends_what_the_guide_says(three):
    r, fake = three()
    r.start()
    st = wait(r)
    assert st["status"] == "done", st["error"]
    order = [q["input"][0]["content"][-1]["text"] for q in fake.requests]
    assert order == [config.MP03_COMMAND.replace("{FRAME_ID}", i) for i in ("SHOT_001_F01", "SHOT_001_F02", "SHOT_002A_F01")]
    assert [names(q) for q in fake.requests] == [["PROP_001", "CHAR_001"], ["PROP_001", "CHAR_001", "SHOT_001_F01"], ["CHAR_001", "SHOT_001_F02"]]
    text = "\n".join(p.get("text", "") for p in fake.requests[0]["input"][0]["content"])
    assert all(x in text for x in ("MP03 CONTRACT", "kịch bản", "bible", "THE SHOT LIST", "THE LOCK LIST", "SHOT_ID: SHOT_002A"))
    assert sorted(p.name for p in Path(r.settings["paths"]["shots"]).iterdir()) == ["SHOT_001_F01.png", "SHOT_001_F02.png", "SHOT_002A_F01.png"]


def test_missing_lock_is_reported(three):
    r, fake = three(locks=("CHAR_001",))
    r.start()
    assert wait(r)["status"] == "manual" and fake.requests == []
    assert r.view()["items"][0]["wait"] == ["PROP_001"]


def test_skip_continues(three):
    r, fake = three([{"text": "STATUS: BLOCKED"}])
    r.start()
    assert wait(r)["failed"] == "SHOT_001_F01"
    r.start(skip="SHOT_001_F01")
    assert wait(r)["status"] == "manual" and len(fake.requests) == 1


def test_shape_note():
    head = b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR"
    size = lambda w, h: head + w.to_bytes(4, "big") + h.to_bytes(4, "big")
    assert shape_note(size(1672, 941), "16:9") == "" and "lệch khổ" in shape_note(size(1586, 992), "16:9")
