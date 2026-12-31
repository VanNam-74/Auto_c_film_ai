import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]
from aifilm.codex_client import CodexClient, explain
from aifilm.codex_client import ApiError, Stopped, output_text

FAKE = """import sys,json,time
sys.stdin.reconfigure(encoding='utf-8'); sys.stdout.reconfigure(encoding='utf-8')
t=sys.stdin.read(); p=lambda **k: print(json.dumps(k),flush=True)
p(type='thread.started',thread_id='T1')
if 'WAIT' in t: time.sleep(60)
if 'LIMIT' in t: p(type='turn.failed',error={'message':'You have hit your usage limit.'}); sys.exit(1)
p(type='item.completed',item={'type':'agent_message','text':'nghĩ'})
p(type='item.completed',item={'type':'agent_message','text':t+'|'+' '.join(sys.argv[1:])})
p(type='turn.completed',usage={'input_tokens':5})
"""


def ask(tmp_path, text, stop=lambda: False, **over):
    (tmp_path / "fake.py").write_text(FAKE, encoding="utf-8")
    c = CodexClient()
    c.command = [sys.executable, str(tmp_path / "fake.py")]
    parts = [{"type": "input_text", "text": text}, {"type": "input_image", "image_url": "data:image/png;base64,AAAA"}]
    return c.ask({"model": "m", "reasoning": {"effort": "high"}, "input": [{"content": parts}], **over}, stop)


def test_reply(tmp_path):
    r = ask(tmp_path, "kịch bản " * 30000)
    out = output_text(r)
    assert r["id"] == "T1" and out.startswith("kịch bản") and "[Attached image 1]" in out and "image_1.png" in out and "resume" not in out


def test_resume(tmp_path):
    assert "resume T0 --image" in output_text(ask(tmp_path, "x", previous_response_id="T0"))


def test_limit_and_stop(tmp_path):
    with pytest.raises(ApiError, match="hạn mức") as e:
        ask(tmp_path, "LIMIT")
    assert not e.value.retry
    with pytest.raises(Stopped):
        ask(tmp_path, "WAIT", stop=lambda: True)
    assert explain("stream disconnected").retry


def test_not_signed_in_is_told(monkeypatch, tmp_path):
    from aifilm import codex_client, config
    from aifilm.runner import Runner
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(codex_client, "signed_in", lambda: False)
    assert codex_client.SIGN_IN in Runner(config.defaults()).prepare()["problems"]


def test_images_fit_five_and_picture_comes_back(tmp_path, monkeypatch):
    import base64
    from aifilm import codex_client
    from fake_chatgpt import picture
    monkeypatch.setattr(codex_client, "HERE", tmp_path)
    made = tmp_path / "home" / "generated_images" / "T1"
    fake = FAKE.replace("p(type='turn.completed'", f"import pathlib; d=pathlib.Path({str(made)!r}); d.mkdir(parents=True); (d/'a.png').write_bytes(b'PNGDATA'); p(type='turn.completed'")
    monkeypatch.setattr(sys.modules[__name__], "FAKE", fake)
    (tmp_path / "fake.py").write_text(fake, encoding="utf-8")
    c = CodexClient()
    c.command = [sys.executable, str(tmp_path / "fake.py")]
    parts = [{"type": "input_text", "text": "x"}] + [{"type": "input_image", "image_url": "data:image/png;base64," + picture(str(i))} for i in range(7)]
    r = c.ask({"model": "m", "reasoning": {"effort": "high"}, "tools": [1], "input": [{"content": parts}]}, lambda: False)
    out = output_text(r)
    assert out.count("--image") == 5 and "[Attached image 2, right half]" in out and "[Attached image 5]" in out
    assert base64.b64decode(r["output"][-1]["result"]) == b"PNGDATA"


def test_too_many_images(tmp_path):
    from aifilm.codex_client import fit_images
    with pytest.raises(ApiError):
        fit_images([tmp_path / f"{i}.png" for i in range(11)])
