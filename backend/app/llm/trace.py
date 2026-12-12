"""Step-by-step record of how one reply was made (shown as "breakdown" in the test lab and inbox).

Each step has a kind (input, embed, search, decision, prompt, llm, tool, output), a title,
a one-line summary, how long it took and free-form details."""
import time
from contextlib import contextmanager


class Trace:
    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose          # lab: also ask the model for a readable summary of its reasoning
        self.steps: list[dict] = []
        self.t0 = time.perf_counter()

    def add(self, kind: str, title: str, summary: str = "", ms: int | None = None, **data) -> dict:
        now = int((time.perf_counter() - self.t0) * 1000)
        # at_ms = when the step started (a step added after it finished passes its duration)
        step = {"kind": kind, "title": title, "summary": summary,
                "at_ms": max(0, now - (ms or 0)), "ms": ms, "data": data}
        self.steps.append(step)
        return step

    @contextmanager
    def step(self, kind: str, title: str, summary: str = "", **data):
        """Times the block; the block can fill step["summary"] and step["data"]."""
        s = self.add(kind, title, summary, **data)
        t = time.perf_counter()
        try:
            yield s
        finally:
            s["ms"] = int((time.perf_counter() - t) * 1000)

    def to_dict(self) -> dict:
        return {"steps": self.steps, "total_ms": int((time.perf_counter() - self.t0) * 1000)}


class NullTrace(Trace):
    """Used when nobody wants the details (load tests): same interface, records nothing."""

    def add(self, kind, title, summary="", ms=None, **data) -> dict:
        return {"kind": kind, "title": title, "summary": summary, "ms": ms, "data": {}}
