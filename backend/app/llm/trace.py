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

    def timing(self) -> dict:
        return timing_summary(self.steps, int((time.perf_counter() - self.t0) * 1000))


def timing_summary(steps: list[dict], work_ms: int) -> dict:
    """Where the time of one reply went, for the strip on top of each reply in the test lab.

    wait  = system delay before work starts (waiting for the customer to finish typing, a free reply
            slot, drafts thrown away); vector = text/photo → embedding; search = FAISS + keyword search;
    ai    = each AI call; tools = order/stock/photo tools; other = prompt building, database, etc.
    work_ms is the time from the start of the work to now (the wait is not part of it)."""
    def ms(st: dict) -> int:
        return int(st.get("ms") or 0)

    wait = queue = redo = vector = search = tools = 0
    ai: list[int] = []
    history = None
    for st in steps:
        k, title = st["kind"], st["title"]
        if k == "decision" and title.startswith("Waited for the customer"):
            wait += ms(st)
        elif k == "decision" and title.startswith("Waited for a free reply slot"):
            queue += ms(st)
        elif k == "decision" and title.startswith("Draft "):
            redo += ms(st)
        elif k == "embed":
            vector += ms(st)
        elif k == "search":
            search += ms(st)
        elif k == "llm":
            ai.append(ms(st))
        elif k == "tool":
            tools += ms(st)
        elif k == "prompt" and history is None:
            history = len(st.get("data", {}).get("history") or [])
    # the "waited" step is measured from the first message to the start of work, so it already holds the
    # queue time (split out here) and any drafts thrown away (reported, not added again)
    wait = max(0, wait - queue)
    other = max(0, work_ms - vector - search - sum(ai) - tools)
    return {"wait_ms": wait, "queue_ms": queue, "redo_ms": redo, "vector_ms": vector, "search_ms": search,
            "ai_ms": ai, "tools_ms": tools, "other_ms": other, "work_ms": work_ms,
            "total_ms": wait + queue + work_ms, "history": history}


class NullTrace(Trace):
    """Used when nobody wants the details (load tests): same interface, records nothing."""

    def add(self, kind, title, summary="", ms=None, **data) -> dict:
        return {"kind": kind, "title": title, "summary": summary, "ms": ms, "data": {}}
