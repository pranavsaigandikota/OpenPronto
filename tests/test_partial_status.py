"""A helper that ran out of steps is not "done"."""
import asyncio
from types import SimpleNamespace

from openpronto.agents import swarm


def test_partial_work_is_reported_as_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "REPORTS", tmp_path)

    class Client:
        async def chat(self, *_a, **_kw):
            return {"content": "Flights start at 90 euros."}

    tasks = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
    results = {1: swarm.SubResult(1, "a", "flights", "done", "found", "90", 3), 2: swarm.SubResult(2, "b", "hotels", "partial", "Partial", "one hotel", 9)}
    job = SimpleNamespace(goal="plan a trip", quiet=True, files=[], board=[])
    status, spoken = asyncio.run(swarm.Swarm._consolidate(SimpleNamespace(client=Client()), job, tasks, results))
    assert status == "partial" and "only partly done: 1 part ran out of steps" in spoken
