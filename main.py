"""Local HTTP interface. Run with python -m uvicorn main:app --reload."""
import json
import os
from contextlib import asynccontextmanager, closing
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

import player_events
from attempts import TurnRequest, reserve_request
from chains import tree_lines
from diagnostics import APP_VERSION, redact, token_summary, utc_now
from engine import generate_turn
from game_views import read_game, snapshot
from identity import IdentityView
from interpreter import INTERPRETER_PROMPT
from registry import Registry
from rules import RULES_VERSION, CATALOG, INJURIES, INJURY_GUIDE, RECOVERY, upgrade_state
from settings import ROOT, WORLD, WORLDS, PROMPT, NARRATOR_PROMPT, mode
from storage import SaveError, database, initialize, transaction, turn_context
from turns import submit


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title="AI Storyteller prototype", lifespan=lifespan, version=APP_VERSION)
app.mount("/assets", StaticFiles(directory=ROOT / "web" / "assets"), name="assets")


@app.exception_handler(SaveError)
async def save_error(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/playtest")
def playtest():
    return FileResponse(ROOT / "web" / "playtest.html")


@app.get("/api/world")
def public_world():
    # Private NPC notes and the key never go to the browser.
    locations = {k: dict(name=w["locations"][k]["name"], title=w["title"]) for k, w in WORLDS.items()}
    items = {k: v for world in WORLDS.values() for k, v in world["items"].items()
             if k not in world.get("features", {})}
    return {"title": WORLD["title"], "locations": locations, "items": items,
            "mode": mode(), "app_version": APP_VERSION}


@app.post("/api/games", status_code=201)
def create_game(start: Literal["normal", "devoted"] = "normal"):
    game_id = str(uuid4())
    state = WORLD["initial_state"]
    opening = WORLD["opening"]
    if start != "normal":
        preset = WORLD.get("_starts", {}).get(start)
        if not preset:
            raise HTTPException(400, "That start is unavailable in this world.")
        state = upgrade_state({**state, **{k:preset[k] for k in ("relationships","actor_locations") if k in preset}})
        opening = preset.get("opening_override", opening)
        if preset.get("opening"):
            opening += "\n\n" + preset["opening"]
    with transaction(write=True) as db:
        db.execute("INSERT INTO games(id,state) VALUES (?,?)", (game_id, json.dumps(state)))
        Registry(db, WORLD["initial_state"]["location"], game_id).sync(state)
        db.execute("INSERT INTO messages(game_id,role,content) VALUES (?,?,?)", (game_id, "assistant", opening))
    return read_game(game_id)


@app.get("/api/games/{game_id}")
def get_game(game_id: str, recent: bool = False):
    return read_game(game_id, recent=recent)


@app.get("/api/games/{game_id}/events")
def earlier_events(game_id: str, before: int = Query(gt=0, le=2**63 - 1)):
    with transaction() as db:
        if not db.execute("SELECT 1 FROM games WHERE id=?", (game_id,)).fetchone():
            raise SaveError(404, "Game not found.")
        return player_events.page(db, game_id, before, limit=15)


@app.get("/api/games/{game_id}/debug-report")
def export_debug_report(game_id: str):
    attempts = []
    with transaction() as db:
        game = snapshot(db, game_id, raw_attempts=attempts)
        events = [json.loads(r["data"]) for r in db.execute("SELECT data FROM state_events WHERE game_id=? ORDER BY revision,sequence", (game_id,))]
    report = redact({
        "format": "ai-storyteller-debug", "format_version": 1, "exported_at": utc_now(),
        "application": {"version": APP_VERSION, "mode": mode(), "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"), "rules_version": RULES_VERSION, "state_authority": "AI proposes typed requests; backend validates and resolves; narrator cannot write state"},
        "coverage_note": "Exact model requests and replies are available only for attempts made after the diagnostics update. Earlier turns still appear in the transcript and change log. No API authorization headers or environment files are included. Story text and private NPC notes are included.",
        "game": game, "world": WORLDS[game["state"]["location"]],
        "prompts": {"mechanics_contract": PROMPT, "interpreter": INTERPRETER_PROMPT, "narrator": NARRATOR_PROMPT},
        "attempts": attempts,
        "token_usage": token_summary(attempts),
        "state_events": events, "mechanical_rules": {"catalog": CATALOG, "injuries": INJURIES, "injury_guide": INJURY_GUIDE, "recovery": RECOVERY},
    })
    report = IdentityView(WORLDS[game["state"]["location"]], game["state"]).project(report)
    filename = f"storyteller-debug-{game_id[:8]}-turn-{game['revision']}.json"
    return Response(json.dumps(report, ensure_ascii=False, indent=2), media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.get('/api/games/{game_id}/backlog.txt')
def export_readable_backlog(game_id: str):
    game=read_game(game_id)
    lines=[f"AI Storyteller {APP_VERSION} — process backlog",f"Game: {game_id}",f"Saved turn: {game['revision']}",'Observable inputs, structured interpretations and backend results.','']
    for entry in game['backlog']:
        lines += [f"=== {entry['status']} | target turn {entry['turn']} | {entry['id']} ===",f"Input: {entry['action']}"]
        for step in entry['stages']:
            lines += ['',step['title']]
            if step['title'] != '1. Read current input' or step['summary'] != entry['action']:
                lines.append(step['summary'])
            if step.get('tree'):
                lines.extend(tree_lines(step['tree']))
            lines += ['- '+item for item in step.get('items',[])]
            if 'data' in step: lines.append(json.dumps(step['data'],ensure_ascii=False,indent=2))
        lines.append('')
    return Response('\n'.join(lines),media_type='text/plain',headers={'Content-Disposition':f'attachment; filename="storyteller-process-{game_id[:8]}.txt"'})


def run_turn(game_id, request=None, *, recent=False, pending_id=None, decision=None):
    extra = submit(game_id, generate_turn, request=request, pending_id=pending_id, decision=decision)
    return {**read_game(game_id, recent=recent), **extra}


@app.post("/api/games/{game_id}/turn")
def play_turn(game_id: str, request: TurnRequest, recent: bool = False):
    return run_turn(game_id, request, recent=recent)


class PendingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal["confirm", "cancel"]


@app.post("/api/games/{game_id}/pending/{pending_id}")
def decide_pending(game_id: str, pending_id: str, decision: PendingDecision, recent: bool = False):
    return run_turn(game_id, recent=recent, pending_id=pending_id, decision=decision.decision)
