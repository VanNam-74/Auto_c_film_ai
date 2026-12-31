import base64
from pathlib import Path

import pytest
from test_step1 import make, wait
from fake_chatgpt import picture
from aifilm import config
from aifilm.runner import Problem
from aifilm.step2 import LockRunner

LOCKS = """PROJECT: T

ASSET_ID: CHAR_001_B
TYPE: CHARACTER
REQUIRED_SOURCE_ATTACHMENTS: NONE
DEPENDENCY_ASSET_IDS: [CHAR_001]

ASSET_ID: CHAR_001
TYPE: CHARACTER
REQUIRED_SOURCE_ATTACHMENTS: Identity photo singer.png
DEPENDENCY_ASSET_IDS: NONE

ASSET_ID: PROP_001
TYPE: PROP
REQUIRED_SOURCE_ATTACHMENTS: NONE
DEPENDENCY_ASSET_IDS: NONE
"""


@pytest.fixture
def two(make):
    def go(script=(), delay=0.0):
        r, fake = make([], delay)
        s = r.settings
        root = Path(s["paths"]["root"])
        s["paths"].update(locks=str(root / "02_LOCKS"), photos=s["paths"]["source"])
        src = Path(s["paths"]["source"])
        (src / "MP02_Tao_Anh_Khoa.txt").write_text("MP02 CONTRACT", encoding="utf-8")
        (src / "singer.png").write_bytes(base64.b64decode(picture("singer")))
        r.plan_path("x").parent.mkdir()
        r.plan_path("ANH_KHOA_LIST.txt").write_text(LOCKS, encoding="utf-8")
        fake.script = list(script)
        return LockRunner(s, poll=0.02), fake
    return go


def texts(req):
    return "\n".join(p.get("text", "") for p in req["input"][0]["content"])


def images(req):
    return [p["image_url"] for p in req["input"][0]["content"] if p["type"] == "input_image"]


def test_sends_what_the_guide_says(two):
    r, fake = two()
    r.start()
    st = wait(r)
    assert st["status"] == "done", st["error"]
    order = [q["input"][0]["content"][-1]["text"] for q in fake.requests]
    assert order == [config.MP02_COMMAND.replace("{ASSET_ID}", i) for i in ("CHAR_001", "CHAR_001_B", "PROP_001")]
    for q in fake.requests:
        t = texts(q)
        assert all(x in t for x in ("MP02 CONTRACT", "kịch bản", "bible", "ASSET_ID: PROP_001"))
        assert "old plan" not in t and "old prompt" not in t and q["tools"][0]["type"] == "image_generation"
        assert "previous_response_id" not in q
    lock = Path(r.settings["paths"]["locks"])
    assert sorted(p.name for p in lock.iterdir()) == ["CHAR_001.png", "CHAR_001_B.png", "PROP_001.png"]
    b64 = [images(q) for q in fake.requests]
    assert b64[0][0].endswith(picture("singer")) and len(b64[0]) == 1
    assert base64.b64decode(b64[1][0].split(",")[1]) == (lock / "CHAR_001.png").read_bytes()
    assert b64[2] == []


def test_existing_image_is_kept(two):
    r, fake = two()
    lock = Path(r.settings["paths"]["locks"])
    lock.mkdir()
    (lock / "CHAR_001.jpg").write_bytes(b"mine")
    r.start()
    assert wait(r)["status"] == "done" and len(fake.requests) == 2
    assert (lock / "CHAR_001.jpg").read_bytes() == b"mine" and not (lock / "CHAR_001.png").exists()


def test_skip_then_manual_image(two):
    r, fake = two([{"text": "STATUS: BLOCKED\nno photo"}])
    r.start()
    st = wait(r)
    assert st["status"] == "error" and st["failed"] == "CHAR_001" and "no photo" in st["error"]
    r.start(skip=st["failed"])
    assert wait(r)["status"] == "manual"
    v = {i["id"]: i for i in r.view()["items"]}
    assert v["PROP_001"]["file"] and v["CHAR_001_B"]["wait"] == ["CHAR_001"]
    Path(r.settings["paths"]["locks"], "CHAR_001.png").write_bytes(base64.b64decode(picture("mine")))
    r.start()
    assert wait(r)["status"] == "done" and len(fake.requests) == 3


def test_moderation_is_not_retried(two):
    r, fake = two([{"status": "failed", "error": {"code": "moderation_blocked", "message": "no"}}])
    r.start()
    st = wait(r)
    assert st["status"] == "error" and "bộ lọc" in st["error"] and len(fake.requests) == 1


def test_missing_source_photo_stops_before_sending(two):
    r, fake = two()
    Path(r.settings["paths"]["source"], "singer.png").unlink()
    r.start()
    assert "ảnh gốc" in wait(r)["error"] and fake.requests == []


def test_missing_document(two):
    r, _ = two()
    r.plan_path("ANH_KHOA_LIST.txt").unlink()
    with pytest.raises(Problem):
        r.start()


def test_deleted_image_is_made_again(two):
    r, fake = two()
    r.start()
    wait(r)
    Path(r.settings["paths"]["locks"], "PROP_001.png").unlink()
    assert r.view()["status"] == "idle"
    r.start()
    assert wait(r)["status"] == "done" and len(fake.requests) == 4


def test_stop(two):
    r, fake = two(delay=30)
    r.start()
    while r.st["stage"] != 2:
        pass
    r.stop()
    assert wait(r)["status"] == "stopped" and fake.cancelled == ["resp_1"]
