import sys
import time
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]
from aifilm import codex_client, config, planfiles, sources
from aifilm.runner import Problem, Runner, clean
from fake_chatgpt import Fake

PLAN = """PROJECT: T
STATUS: READY

SHOT_ID: SHOT_001
FRAME_COUNT: 1
FRAME: SHOT_001_F01 | START | 0 | SHOT_001_F01 | GENERATE | NONE | a | b | NONE
INPUT MP03: REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=NONE ; FRAME_DEPENDENCIES=[SHOT_001_F01: NONE]
INPUT MP04: REQUIRED_SHOT_FRAMES=[SHOT_001_F01: START @ 0] ; REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=[SHOT_001.1_F01]

SHOT_ID: SHOT_001.1
FRAME_COUNT: 1
FRAME: SHOT_001.1_F01 | START | 0 | SHOT_001.1_F01 | GENERATE | NONE | a | b | NONE
INPUT MP03: REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=[SHOT_001_F01] ; FRAME_DEPENDENCIES=[SHOT_001.1_F01: NONE]
INPUT MP04: REQUIRED_SHOT_FRAMES=[SHOT_001.1_F01: START @ 0] ; REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=NONE"""
LOCKS = "PROJECT: T\n\nASSET_ID: CHAR_001\nDEPENDENCY_ASSET_IDS: NONE"
ROWS = """PROJECT: T
SCENE_ID | SHOT_ID | EDIT_IN | EDIT_OUT | EDIT_DURATION_S | STORY_BEAT | CAMERA | FRAME_COUNT | FRAME_IDS
SC_01 | SHOT_001 | 0 | 4 | 4 | x | y | 1 | SHOT_001_F01
SC_01 | SHOT_001.1 | 4 | 6 | 2 | x | y | 1 | SHOT_001.1_F01"""
END = "\nEND_OF_FILE"
GOOD = [PLAN + END, LOCKS + END, ROWS + END]


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(codex_client, "signed_in", lambda: True)
    src, prompts = tmp_path / "MV" / "00_SOURCE", tmp_path / "prompts"
    src.mkdir(parents=True), prompts.mkdir()
    (src / "SCRIPT.txt").write_text("kịch bản", encoding="utf-8")
    (src / "VISUAL_BIBLE.txt").write_text("bible", encoding="utf-8")
    (src / "MP04_x.txt").write_text("old prompt", encoding="utf-8")
    (src / "SHOT_LIST.txt").write_text("old plan", encoding="utf-8")
    (prompts / "MP01_Lap.txt").write_text("MP01 CONTRACT", encoding="utf-8")

    def go(script, delay=0.0, **over):
        fake = Fake(script, delay)
        monkeypatch.setattr(codex_client, "CodexClient", lambda: fake)
        s = config.defaults()
        s["paths"].update(root=str(tmp_path / "MV"), source=str(src), prompts=str(prompts), plan=str(tmp_path / "MV" / "01_PLAN"))
        s.update(note="ghi chú của tôi", **over)
        return Runner(s, poll=0.02), fake
    return go


def wait(r):
    r.thread.join(15)
    assert not r.thread.is_alive()
    return r.st


def test_happy_path(make):
    r, fake = make(GOOD)
    r.start()
    st = wait(r)
    assert st["status"] == "done", st["error"]
    assert st["summary"] == {"shots": 2, "frames": 2, "locks": 1} and st["warnings"] == []
    for n, t in (("SHOT_PLAN.txt", PLAN), ("ANH_KHOA_LIST.txt", LOCKS), ("SHOT_LIST.txt", ROWS)):
        assert r.plan_path(n).read_text(encoding="utf-8") == t + "\n"
    sent = "\n".join(p["text"] for p in fake.requests[0]["input"][0]["content"])
    for want in ("MP01 CONTRACT", "kịch bản", "ghi chú của tôi", config.MP01_COMMAND):
        assert want in sent
    assert "old prompt" not in sent and "old plan" not in sent
    assert [q.get("previous_response_id") for q in fake.requests] == [None, "resp_1", "resp_2"]


def test_old_files_archived(make):
    r, _ = make(GOOD)
    r.plan_path("x").parent.mkdir()
    r.plan_path("SHOT_PLAN.txt").write_text("bản cũ", encoding="utf-8")
    with pytest.raises(Problem):
        r.start()
    r.start(archive_ok=True)
    assert wait(r)["status"] == "done"
    kept = list(Path(r.settings["paths"]["root"], "_ARCHIVE").rglob("SHOT_PLAN.txt"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "bản cũ"


def test_truncated_reply_is_continued(make):
    lines = PLAN.split("\n")
    first = {"text": "\n".join(lines[:9]) + "\nSHOT_ID: SHO", "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}}
    r, fake = make([first, "\n".join(lines[9:]) + END, *GOOD[1:]])
    r.start()
    assert wait(r)["status"] == "done"
    assert lines[8] in fake.requests[1]["input"][0]["content"][0]["text"]
    assert [x for x in r.plan_path("SHOT_PLAN.txt").read_text(encoding="utf-8").split("\n") if x] == [x for x in lines if x]


def test_missing_end_mark_asks_again(make):
    r, fake = make([PLAN, "END_OF_FILE", *GOOD[1:]])
    r.start()
    assert wait(r)["status"] == "done" and len(fake.requests) == 4
    assert r.plan_path("SHOT_PLAN.txt").read_text(encoding="utf-8") == PLAN + "\n"


def test_blocked_keeps_old_files(make):
    r, _ = make(["STATUS: BLOCKED\nMissing Visual Bible"])
    r.start()
    st = wait(r)
    assert st["status"] == "error" and "Missing Visual Bible" in st["error"] and r.existing() == []


def test_partial_is_saved_with_warning(make):
    r, _ = make([PLAN.replace("STATUS: READY", "STATUS: PARTIAL; SHOT_011 blocked") + END, *GOOD[1:]])
    r.start()
    st = wait(r)
    assert st["status"] == "done" and any("PARTIAL" in w for w in st["warnings"])


def test_retry_then_ok(make):
    r, fake = make([codex_client.explain("stream disconnected"), {"status": "failed", "error": {"message": "server"}}, *GOOD])
    r.start()
    assert wait(r)["status"] == "done" and len(fake.requests) == 5


def test_signed_out_does_not_retry(make):
    r, fake = make([codex_client.explain("401 Unauthorized")])
    r.start()
    st = wait(r)
    assert st["status"] == "error" and "đăng nhập" in st["error"] and len(fake.requests) == 1


def test_stop_then_resume(make):
    r, fake = make(GOOD[:1])
    r.start()
    while "SHOT_PLAN.txt" not in r.st["done"]:
        time.sleep(0.005)
    r.stop()
    r.thread.join(15)
    assert r.st["done"] == ["SHOT_PLAN.txt"] and r.existing() == []
    fake.script = GOOD[1:]
    n = len(fake.requests)
    assert r.prepare()["resume"] == ["SHOT_PLAN.txt"]
    r.start()
    assert wait(r)["status"] == "done" and len(fake.requests) == n + 2


def test_stop_cancels_on_server(make):
    r, fake = make(GOOD, delay=30)
    r.start()
    while r.st["stage"] != 2:
        time.sleep(0.005)
    r.stop()
    assert wait(r)["status"] == "stopped" and fake.cancelled == ["resp_1"]


def test_changed_source_starts_over(make):
    r, _ = make([GOOD[0], codex_client.explain("x")])
    r.start()
    assert wait(r)["status"] == "error"
    Path(r.settings["paths"]["source"], "SCRIPT.txt").write_text("bản mới hơn", encoding="utf-8")
    assert r.prepare()["resume"] == []


def test_restart_while_running(make):
    r, _ = make(GOOD)
    r.set(status="running")
    assert Runner(r.settings).st["status"] == "stopped"


def test_skip_then_manual_files(make):
    r, _ = make([])
    r.skip()
    r.plan_path("x").parent.mkdir()
    for n, t in (("SHOT_PLAN.txt", PLAN), ("ANH_KHOA_LIST.txt", LOCKS), ("SHOT_LIST.txt", ROWS)):
        r.plan_path(n).write_text(t, encoding="utf-8")
    assert r.view()["status"] == "manual"
    time.sleep(2.1)
    assert r.view()["status"] == "done"


def test_check_finds_problems():
    bad = PLAN.replace("REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=[SHOT_001_F01]", "REQUIRED_LOCK_IDS=[PROP_009] ; REQUIRED_CONTINUITY_IDS=[SHOT_099_F01]")
    _, w = planfiles.check({"SHOT_PLAN.txt": bad, "ANH_KHOA_LIST.txt": LOCKS, "SHOT_LIST.txt": ROWS.rsplit("\n", 1)[0]})
    text = "\n".join(w)
    assert "PROP_009" in text and "SHOT_099_F01" in text and "SHOT_001.1" in text


def test_clean_code_fence():
    assert clean("```text\nPROJECT: A\nx\nEND_OF_FILE\n```") == ("PROJECT: A\nx", True)


def test_settings_validation():
    d = config.defaults()
    with pytest.raises(ValueError):
        config.merge(d, {"paths": {"root": "abc"}})
    with pytest.raises(ValueError):
        config.merge(d, {"model": "khong-co"})


def test_refusal():
    with pytest.raises(codex_client.ApiError):
        codex_client.output_text({"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]})


def test_server_guard(make, monkeypatch):
    import app as web
    c = web.create_app().test_client()
    assert c.get("/api/state").status_code == 403
    assert c.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert c.get("/").status_code == 200


def test_picks_remembered(tmp_path):
    (tmp_path / "SCRIPT.txt").write_text("a")
    (tmp_path / "SHOT_PLAN.txt").write_text("a")
    got = {f["name"]: f["send"] for f in sources.list_files(tmp_path, {"SHOT_PLAN.txt": True})}
    assert got == {"SCRIPT.txt": True, "SHOT_PLAN.txt": True}


def test_shot_without_frame_is_one_warning():
    none = "\n\nSHOT_ID: SHOT_002\nFRAME_COUNT: 0\nFRAME: NONE\nINPUT MP03: NONE\nINPUT MP04: NONE"
    _, w = planfiles.check({"SHOT_PLAN.txt": PLAN + none, "ANH_KHOA_LIST.txt": LOCKS, "SHOT_LIST.txt": ROWS + "\nSC_02 | SHOT_002 | 6 | 9 | 3 | x | y | 0 | NONE"})
    assert w == ["Shot chưa có frame nào để tạo ảnh: SHOT_002"]
