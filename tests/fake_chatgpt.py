import base64
import json
import struct
import time
import zlib
from pathlib import Path

from aifilm.codex_client import Stopped


def picture(seed):
    color = zlib.crc32(seed.encode()).to_bytes(4, "big")[:3]
    rows = (b"\0" + color * 320) * 180

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 320, 180, 8, 2, 0, 0, 0))
    return base64.b64encode(raw + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")).decode()


class Fake:

    def __init__(self, script=None, delay=0.0, folder=None):
        self.script, self.delay, self.folder = list(script or []), delay, folder
        self.requests, self.cancelled = [], []

    def ask(self, payload, stopping, started=lambda rid: None):
        self.requests.append(json.loads(json.dumps(payload)))
        item = self.script.pop(0) if self.script else self.from_folder(payload)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            item = {"text": item}
        rid = f"resp_{len(self.requests)}"
        started(rid)
        end = time.time() + self.delay
        while time.time() < end:
            if stopping():
                self.cancelled.append(rid)
                raise Stopped
            time.sleep(0.01)
        image = [{"type": "image_generation_call", "result": item["image"]}] if item.get("image") else []
        return {"id": rid, "status": item.get("status", "completed"), "incomplete_details": item.get("incomplete_details"), "error": item.get("error"),
                "output": [*image, {"type": "message", "content": [{"type": "output_text", "text": item.get("text", "")}]}]}

    def from_folder(self, body):
        ask = body["input"][0]["content"][-1]["text"]
        if body.get("tools"):
            return {"image": picture(ask), "text": "STATUS: CANDIDATE"}
        if ask.startswith("Execute MP04"):
            return "SHOT_ID: X\nSTART IMAGE: A\nEND IMAGE: NONE\nVIDEO PROMPT (EN):\nCreate one continuous video."
        rule = ask[ask.rindex("Reply with only"):]
        name = next(n for n in ("SHOT_PLAN.txt", "ANH_KHOA_LIST.txt", "SHOT_LIST.txt") if n in rule)
        return Path(self.folder, name).read_text(encoding="utf-8-sig") + "\nEND_OF_FILE"
