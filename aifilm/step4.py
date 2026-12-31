import re
from pathlib import Path

from . import planfiles, sources
from .codex_client import output_text
from .runner import Problem, find_prompt
from .step2 import find_in
from .step3 import PLAN, FrameRunner


class VideoRunner(FrameRunner):
    STATE, OUT, COMMAND, STEP, WHAT, SOURCE, EXT = "step4.json", "video", "command4", 4, "prompt video", PLAN, ".txt"

    def parse(self, text):
        out = []
        for b in planfiles.blocks(text, "SHOT_ID"):
            need = planfiles.field(b, "INPUT MP04")
            own = planfiles.inline(need, "REQUIRED_SHOT_FRAMES")
            first = own[0] if own else planfiles.first_id(b) + "_F01"
            out.append({"id": first, "shot": planfiles.first_id(b), "frames": own or [first],
                        "locks": planfiles.inline(need, "REQUIRED_LOCK_IDS"),
                        "deps": list(dict.fromkeys([*(own or [first]), *planfiles.inline(need, "REQUIRED_CONTINUITY_IDS")])),
                        "end": bool(re.search(r"(?m)^FRAME:[^|\n]*\|\s*END\b", b)), "next": ""})
        for a, b in zip(out, out[1:]):
            if not a["end"]:
                a["next"] = b["id"]
        return out

    def image(self, asset):
        path = Path(self.settings["paths"]["video"]) / (asset + self.EXT)
        return path if planfiles.ID.fullmatch(asset) and path.is_file() else None

    def find(self, ref):
        paths = self.settings["paths"]
        return find_in(paths["shots"], ref) or find_in(paths["locks"], ref)

    def docs(self):
        (_, _), *rest = super().docs()
        found = [p for k in ("source", "prompts") if (p := find_prompt(self.settings["paths"][k], "MP04"))]
        want = re.search(r"VIDEO PROMPT (\d+\.\d+)", self.settings["command4"])
        right = [p for p in found if want and f"VIDEO PROMPT {want[1]}" in sources.read_text(p)[:600]]
        return [("MP04_Tao_Prompt_Video.txt", (right or found or [None])[0]), *rest]

    def references(self, asset):
        ids = dict.fromkeys([*asset["frames"], *asset["locks"], *asset["deps"], asset["next"]])
        return [p for i in ids if i and (p := self.find(i))]

    def _make(self, cfg, api, asset):
        payload = {"model": cfg["model"], "reasoning": {"effort": cfg["effort"]},
                   "input": [{"role": "user", "content": self.parts(cfg, asset)}]}
        text = output_text(self._send(api, cfg, payload)).strip()
        text = re.sub(r"^```[^\n]*\n|\n?```$", "", text)
        if re.search(r"STATUS:\W*BLOCKED", text) or not re.search(r"START IMAGE:.*VIDEO PROMPT[^\n]*:\s*\S", text, re.S):
            raise Problem(f"{asset['shot']}: ChatGPT không viết prompt. {text[:800]}")
        self.set(stage=3)
        self._store(cfg, asset["id"], (text + "\n").encode("utf-8"))
