import re
from pathlib import Path

from . import planfiles
from .runner import Problem, find_prompt
from .step2 import LockRunner, find_in

PLAN = "SHOT_PLAN.txt"


class FrameRunner(LockRunner):
    STATE, OUT, COMMAND, STEP, WHAT, SOURCE = "step3.json", "shots", "command3", 3, "ảnh phân cảnh", PLAN

    def parse(self, text):
        out = []
        for b in planfiles.blocks(text, "SHOT_ID"):
            need = planfiles.field(b, "INPUT MP03")
            locks = planfiles.inline(need, "REQUIRED_LOCK_IDS")
            before = planfiles.inline(need, "REQUIRED_CONTINUITY_IDS")
            chain = need.split("FRAME_DEPENDENCIES=", 1)[-1]
            ratio = planfiles.field(b, "ASPECT_RATIO")
            for line in re.findall(r"(?m)^FRAME:[ \t]*(?![ \t]|NONE\b)(.+)$", b):
                cells = [c.strip() for c in line.split("|")]
                m = re.search(re.escape(cells[0]) + r":\s*(\[[^\]]*\]|NONE)", chain)
                own = planfiles.ID.findall(m[1]) if m else []
                out.append({"id": cells[0], "locks": locks, "deps": list(dict.fromkeys(before + own)), "ratio": ratio,
                            "reuse": cells[5] if len(cells) > 5 and cells[4].upper() == "REUSE" else ""})
        return out

    def find(self, ref):
        return self.image(ref) or find_in(self.settings["paths"]["locks"], ref)

    def docs(self):
        (_, _), script, bible, locks = super().docs()
        src = self.settings["paths"]["source"]
        plans = [(n, p if (p := self.plan_path(n)).is_file() else None) for n in ("SHOT_LIST.txt", PLAN)]
        prompt = find_prompt(src, "MP03") or find_prompt(self.settings["paths"]["prompts"], "MP03")
        return [("MP03_Tao_Anh_Phan_Canh.txt", prompt), script, bible, *plans, locks]

    def references(self, asset):
        if asset["reuse"]:
            raise Problem(f"{asset['id']} được ghi dùng lại ảnh có sẵn ({asset['reuse']}). Hãy lưu ảnh đó thành {asset['id']}.png "
                          f"trong {Path(self.settings['paths']['shots']).name}.")
        rank = {"PROP": 0, "ENV": 1}
        locks = sorted(asset["locks"], key=lambda i: rank.get(i.split("_")[0], 2))
        return [self.find(i) for i in dict.fromkeys([*locks, *asset["deps"]])]
