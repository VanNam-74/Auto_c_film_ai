from pathlib import Path

import pytest
from test_step1 import make, wait
from test_step3 import names, three
from aifilm import config
from aifilm.step4 import VideoRunner
import base64
from fake_chatgpt import picture

OK = "SHOT_ID: X\nSTART IMAGE: A\nEND IMAGE: NONE\nVIDEO PROMPT (EN):\nCreate one continuous video."
FULL = ("INPUT MP04: REQUIRED_SHOT_FRAMES=[SHOT_001_F01: START @ 0, SHOT_001_F02: END @ 4] ; REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=NONE",
        "INPUT MP04: REQUIRED_SHOT_FRAMES=[SHOT_002A_F01: START @ 0] ; REQUIRED_LOCK_IDS=[CHAR_001] ; REQUIRED_CONTINUITY_IDS=[SHOT_001_F02]")


@pytest.fixture
def four(three):
    def go(script, shots=("SHOT_001_F01", "SHOT_001_F02", "SHOT_002A_F01", "SHOT_003_F01")):
        r, fake = three()
        plan = r.plan_path("SHOT_PLAN.txt")
        text = plan.read_text(encoding="utf-8")
        for line in FULL:
            text = text.replace("INPUT MP04: NONE", line, 1)
        text += ("\nSHOT_ID: SHOT_003\nFRAME: SHOT_003_F01 | START | 0 | x | GENERATE | NONE | a | b | NONE\n"
                 "INPUT MP04: REQUIRED_SHOT_FRAMES=[SHOT_003_F01: START @ 0] ; REQUIRED_LOCK_IDS=NONE ; REQUIRED_CONTINUITY_IDS=NONE\n")
        plan.write_text(text, encoding="utf-8")
        p = r.settings["paths"]
        p["video"] = str(Path(p["root"]) / "04_VIDEO_PROMPTS")
        Path(p["source"], "MP04_a.txt").write_text("UNIVERSAL VIDEO PROMPT REVISION 3.3 OLD", encoding="utf-8")
        Path(p["prompts"]).mkdir(exist_ok=True)
        if p["prompts"] != p["source"]:
            Path(p["prompts"], "MP04_b.txt").write_text("UNIVERSAL VIDEO PROMPT 3.4 NEW", encoding="utf-8")
        Path(p["shots"]).mkdir(exist_ok=True)
        for n in shots:
            Path(p["shots"], n + ".png").write_bytes(base64.b64decode(picture(n)))
        fake.script = list(script)
        return VideoRunner(r.settings, poll=0.02), fake
    return go


def test_one_file_per_shot_with_right_images(four):
    r, fake = four([OK] * 3)
    r.start()
    st = wait(r)
    assert st["status"] == "done", st["error"]
    assert [q["input"][0]["content"][-1]["text"] for q in fake.requests] == [config.MP04_COMMAND.replace("{SHOT_ID}", i) for i in ("SHOT_001", "SHOT_002A", "SHOT_003")]
    assert [names(q) for q in fake.requests] == [["SHOT_001_F01", "SHOT_001_F02", "CHAR_001"], ["SHOT_002A_F01", "CHAR_001", "SHOT_001_F02", "SHOT_003_F01"], ["SHOT_003_F01"]]
    text = "\n".join(p.get("text", "") for p in fake.requests[0]["input"][0]["content"])
    assert "3.4 NEW" in text and "3.3 OLD" not in text and all("tools" not in q for q in fake.requests)
    out = Path(r.settings["paths"]["video"])
    assert sorted(p.name for p in out.iterdir()) == ["SHOT_001_F01.txt", "SHOT_002A_F01.txt", "SHOT_003_F01.txt"]
    assert (out / "SHOT_001_F01.txt").read_text(encoding="utf-8") == OK + "\n"


def test_blocked_stops_and_missing_frame_waits(four):
    r, fake = four(["STATUS: BLOCKED\nEXCEPTION: x"])
    r.start()
    st = wait(r)
    assert st["status"] == "error" and "BLOCKED" in st["error"] and not list(Path(r.settings["paths"]["root"]).glob("04*/*"))


def test_missing_frame(four):
    r, fake = four([OK], shots=("SHOT_003_F01",))
    r.start()
    assert wait(r)["status"] == "manual" and len(fake.requests) == 1
    assert r.view()["items"][0]["wait"] == ["SHOT_001_F01", "SHOT_001_F02"]
