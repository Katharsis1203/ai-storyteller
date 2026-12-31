"""Local startup configuration shared by storage, API and narration."""
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from rules import upgrade_state

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def mode():
    return os.getenv("STORYTELLER_MODE", "demo").strip().lower()


def _load_world(filename):
    world = json.loads((ROOT / filename).read_text(encoding="utf-8"))
    world["initial_state"] = upgrade_state(world["initial_state"])
    return world


WORLD = _load_world("world.json")
INN = _load_world("inn.json")
INN["items"].setdefault("healing_leaf", "Healing leaf")
WORLDS = {"inn": INN, **dict.fromkeys(WORLD["locations"], WORLD)}
PROMPT = (ROOT / "prompt.txt").read_text(encoding="utf-8")
NARRATOR_PROMPT = (ROOT / "narrator_prompt.txt").read_text(encoding="utf-8")
