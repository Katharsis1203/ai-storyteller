"""Repeatable local measurements. Uses temporary saves and synthetic provider replies."""
import json
import os
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import engine
import main
import rules


def median_ms(fn, count=7):
    fn()  # Warm imports, schema generation and OS caches.
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(samples), 2)


def batch():
    state = rules.upgrade_state(engine.INN["initial_state"])
    for n in range(200):
        key = f"cup_{n}"
        state["objects"][key] = dict(name=key, material="wood", condition="intact",
                                      source="narration", location="inn")
        state["item_owners"][key] = "floor"
    commands = [dict(type=k) for k in ("observe", "wait", "take_letter", "read_letter",
                                       "paper_cut", "accept_challenge")]

    def resolve():
        result = rules.resolve_commands(state, commands, engine.INN)
        if len(result.events) != len(commands):
            raise RuntimeError("Benchmark batch did not complete")

    return median_ms(resolve)


def provider_reply(payload):
    return httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"),
                          json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]})


def prompt_sizes(client, start):
    game_id = client.post("/api/games?start=" + start).json()["id"]
    action = "I survey my surroundings very carefully."
    proposal = dict(actions=[dict(label="Observe", evidence=action, classification="explicit",
                                  explanation="Current observation", command=dict(type="observe"))])
    narration = dict(narration="Water drips.", summary="The player listened.")
    with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
            engine.httpx, "post", side_effect=[provider_reply(proposal), provider_reply(narration)]) as post:
        result = client.post(f"/api/games/{game_id}/turn", json=dict(action=action, revision=0))
        result.raise_for_status()
        if result.json()["revision"] != 1 or post.call_count != 2:
            raise RuntimeError("Expected one interpreted and narrated turn")
        return [sum(len(m["content"]) for m in call.kwargs["json"]["messages"])
                for call in post.call_args_list]


def history(client, turns):
    base = "/api/games/" + client.post("/api/games").json()["id"]
    for revision in range(turns):
        client.post(base + "/turn?recent=true", json=dict(action="Wait", revision=revision)).raise_for_status()
    for name, suffix in (("Full", ""), ("Recent", "?recent=true")):
        def read():
            response = client.get(base + suffix)
            response.raise_for_status()
            return response
        print(f"{name} snapshot, {turns} turns: {len(read().content):,} bytes, median {median_ms(read)} ms")


def run():
    with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, STORYTELLER_DB=str(Path(folder) / "benchmark.db"), STORYTELLER_MODE="demo"
    ), TestClient(main.app) as client:
        print(f"Six roots, 200 objects, resolution only: median {batch()} ms")
        for start in ("normal", "devoted"):
            interpreter, narrator = prompt_sizes(client, start)
            print(f"{start} input characters: interpreter {interpreter:,}, narrator {narrator:,}")
        history(client, 25)


if __name__ == "__main__":
    run()
