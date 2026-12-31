import threading
import time


class Flow:
    def __init__(self, steps, pause=1.0):
        self.steps, self.pause = steps, pause
        self.lock = threading.RLock()
        self.on, self.at, self.notice, self.ready = False, 0, "", 0
        threading.Thread(target=self._loop, daemon=True).start()

    def auto(self):
        return self.steps[0].settings.get("flow") == "auto"

    def begin(self, index):
        self.on, self.at, self.notice, self.ready = self.auto(), index, "", 0

    def end(self, notice=""):
        self.on, self.notice = False, notice

    def view(self):
        return {"mode": "auto" if self.auto() else "review", "on": self.on, "notice": self.notice}

    def _loop(self):
        while True:
            time.sleep(self.pause)
            try:
                self.tick()
            except Exception as e:
                self.end(f"Không tự chuyển bước được: {e}")

    def tick(self):
        with self.lock:
            if not self.on:
                return
            step = self.steps[self.at]
            if step.busy():
                self.ready = 0
                return
            status = step.view()["status"]
            again = self.at > 0 and status == "manual" and step._next()
            if status != "done" and not again:
                self.ready = 0
                return
            self.ready += 1
            if self.ready < 2:
                return
            self.ready = 0
            if again:
                step.start(keep=True)
            elif self.at == len(self.steps) - 1:
                self.end()
            else:
                self._next_step()

    def _next_step(self):
        if self.at == 0:
            old = [f"bước {i + 1}: {n} file" for i, s in enumerate(self.steps) if i and (n := sum(bool(x["file"]) for x in s.view()["items"]))]
            if old:
                self.end("Tạm dừng tự động: đã có sẵn kết quả từ trước (" + ", ".join(old) + "), có thể không khớp kế hoạch vừa làm. "
                         "Muốn làm lại thì chuyển các file đó ra khỏi folder. Muốn dùng tiếp thì giữ nguyên. Sau đó bấm chạy tiếp.")
                return
        self.at += 1
        step = self.steps[self.at]
        if step.view()["status"] != "done":
            step.start()
