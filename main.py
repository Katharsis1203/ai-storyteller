"""Run with: python -m uvicorn main:app --reload"""
import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from uuid import uuid4
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from engine import ROOT, WORLD, WORLDS, PROMPT, NARRATOR_PROMPT, ModelError, call_model, explain_saved_state, generate_turn, is_inspection, mode
from force import features_for
from identity import IdentityView
from relationships import migrate_attachments
from rules import Resolution, RULES_VERSION, CATALOG, INJURIES, INJURY_GUIDE, RECOVERY, describe_changes, resolve_action, resolve_commands, upgrade_state
from interpreter import INTERPRETER_PROMPT, interpret_action, stage
from diagnostics import APP_VERSION, readable_attempt, redact, utc_now
from perception import known_features, explored
from memory import Memory, WINDOW, scene_history
import zone
import experience
import situation
from objects import reserved, player_claims, proposed_items, item_key, enforce_ownership
from rules import promote_items
from registry import Registry, import_world, install
from chains import tree_lines


def database():
    connection = sqlite3.connect(os.getenv("STORYTELLER_DB", str(ROOT / "storyteller.sqlite3")), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


@asynccontextmanager
async def lifespan(app):
    with closing(database()) as db, db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS games (
                id TEXT PRIMARY KEY,
                revision INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY,
                game_id TEXT NOT NULL REFERENCES games(id),
                role TEXT NOT NULL,
                content TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS messages_game ON messages(game_id, id);
            CREATE TABLE IF NOT EXISTS turn_changes (
                game_id TEXT NOT NULL REFERENCES games(id),
                revision INTEGER NOT NULL,
                action TEXT NOT NULL,
                changes TEXT NOT NULL,
                PRIMARY KEY(game_id, revision)
            );
            CREATE TABLE IF NOT EXISTS debug_attempts (
                id TEXT PRIMARY KEY,
                game_id TEXT NOT NULL REFERENCES games(id),
                started_at TEXT NOT NULL,
                data TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS debug_attempts_game ON debug_attempts(game_id, started_at);
            CREATE TABLE IF NOT EXISTS turn_requests (
                game_id TEXT NOT NULL REFERENCES games(id), request_id TEXT NOT NULL,
                payload TEXT NOT NULL, status TEXT NOT NULL,
                PRIMARY KEY(game_id, request_id)
            );
            CREATE TABLE IF NOT EXISTS state_events (
                id TEXT PRIMARY KEY, game_id TEXT NOT NULL REFERENCES games(id),
                revision INTEGER NOT NULL, request_id TEXT NOT NULL, sequence INTEGER NOT NULL,
                data TEXT NOT NULL, UNIQUE(game_id,request_id,sequence)
            );
            CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON state_events
                BEGIN SELECT RAISE(ABORT, 'State events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON state_events
                BEGIN SELECT RAISE(ABORT, 'State events are append-only'); END;
            CREATE TABLE IF NOT EXISTS pending_actions (
                id TEXT PRIMARY KEY, game_id TEXT NOT NULL REFERENCES games(id),
                revision INTEGER NOT NULL, status TEXT NOT NULL,
                created_at TEXT NOT NULL, payload TEXT NOT NULL
            );
        """)
        if "outcomes" not in {r["name"] for r in db.execute("PRAGMA table_info(turn_changes)")}:
            db.execute("ALTER TABLE turn_changes ADD COLUMN outcomes TEXT NOT NULL DEFAULT '[]'")
        db.execute("BEGIN IMMEDIATE")
        install(db)
        situation.install(db)
        for world_id, definition in WORLDS.items():
            if world_id == definition["initial_state"]["location"]:
                import_world(db, world_id, definition)
        # Backfill only the new fields; preserve inventory, money, history and revision.
        for row in db.execute("SELECT id,state FROM games").fetchall():
            state = json.loads(row["state"])
            history = [] if "item_owners" in state else [{"action": r["action"], "changes": json.loads(r["changes"])} for r in db.execute("SELECT action,changes FROM turn_changes WHERE game_id=? ORDER BY revision", (row["id"],))]
            upgraded = upgrade_state(state, history)
            definition = WORLDS.get(upgraded["location"])
            if not definition:
                continue
            migrate_attachments(upgraded, definition)
            registry = Registry(db, definition["initial_state"]["location"], row["id"])
            # Recover existing helper travel from the previous registry snapshot.
            if "actor_locations" not in upgraded:
                for npc in definition.get("npcs",[]):
                    a = npc.get("agency",{})
                    if a.get("destination") and npc["id"] in registry.get_location_contents(a["destination"]):
                        upgraded.setdefault("actor_locations",{})[npc["id"]] = a["destination"]
                        upgraded["flags"].setdefault(a["agreement"],True)
            if upgraded != state or not db.execute(
                    "SELECT 1 FROM game_entities WHERE game_id=? AND entity='player'", (row["id"],)
            ).fetchone():
                registry.rebuild(upgraded)
            if upgraded != state:
                db.execute("UPDATE games SET state=? WHERE id=?", (json.dumps(upgraded), row["id"]))
    yield


app = FastAPI(title="AI Storyteller prototype", lifespan=lifespan)


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    action: str = Field(min_length=1, max_length=2000)
    revision: int = Field(ge=0)
    intent: Literal["story", "inspect"] = "story"
    playtest: bool = False
    request_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,80}$")


def reaction_options(db, game_id, world, state):
    records = db.execute("SELECT action,outcomes FROM turn_changes WHERE game_id=? ORDER BY revision DESC LIMIT 3",
                         (game_id,)).fetchall()
    return zone.reaction_options([dict(action=r["action"],outcomes=json.loads(r["outcomes"]))
                                  for r in records],world,state)


def read_game(game_id):
    with closing(database()) as db:
        game = db.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
        if game is None:
            raise HTTPException(404, "Game not found.")
        state = json.loads(game["state"])
        room_world = WORLDS.get(state["location"])
        if room_world and "_zone" in room_world:
            room_world = Registry(db,room_world["initial_state"]["location"],game_id).get_relevant_context(
                room_world,state,"")
        reactions = reaction_options(db,game_id,room_world,state)
        messages = [dict(r) for r in db.execute("SELECT role,content FROM messages WHERE game_id=? ORDER BY id", (game_id,))]
        records = db.execute("SELECT revision,action,changes,outcomes FROM turn_changes WHERE game_id=? ORDER BY revision", (game_id,)).fetchall()
        attempts = [json.loads(r['data']) for r in db.execute('SELECT data FROM debug_attempts WHERE game_id=? ORDER BY started_at,rowid',(game_id,))]
        pending = db.execute("SELECT * FROM pending_actions WHERE game_id=? AND status IN ('awaiting_confirmation','needs_clarification','processing') ORDER BY created_at DESC,rowid DESC LIMIT 1",(game_id,)).fetchone()
    if state["location"] not in WORLDS:
        raise HTTPException(409, "This save uses an earlier map. Start a new game.")
    change_log = [{"revision": r["revision"], "action": r["action"], "changes": json.loads(r["changes"]), "outcomes": json.loads(r["outcomes"])} for r in records]
    last_changes = change_log[-1] if change_log else None
    proposal=None
    if pending:
        payload=json.loads(pending['payload'])
        proposal={k:payload.get(k) for k in ('question','request_labels','commands','preview_changes','source_input')}
        proposal.update(id=pending['id'],revision=pending['revision'],status=pending['status'])
    names = {**room_world["items"],**{k:v["name"] for k,v in state.get("objects",{}).items()}}
    known = known_features({"state":state,"change_log":change_log})
    surroundings = zone.surroundings(state,known,room_world)
    shortcuts = [{"action":s["action"],"label":s["label"]} for s in zone.shortcuts(state, room_world)]
    result = {"shortcuts":shortcuts,"surroundings":surroundings, "item_names": {k:names[k] for k in state["inventory"] if k in names}, "id": game["id"], "revision": game["revision"], "state": state, "summary": game["summary"], "messages": messages, "last_changes": last_changes, "change_log": change_log, "mode": mode(), "app_version": APP_VERSION,'pending_action':proposal,'backlog':[readable_attempt(a) for a in attempts]}
    result["reactions"] = [] if pending else [c["intent"] for c in reactions]
    return IdentityView(WORLDS[state["location"]], state).project(result)


def save_attempt(attempt, db=None):
    if db is None:
        with closing(database()) as connection, connection:
            save_attempt(attempt, connection)
        return
    db.execute("INSERT INTO debug_attempts(id,game_id,started_at,data) VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (attempt["id"], attempt["game_id"], attempt["started_at"], json.dumps(redact(attempt))))


def reserve_request(game_id, request):
    if request.request_id is None:
        return False
    payload = json.dumps(request.model_dump(), sort_keys=True)
    with closing(database()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT payload,status FROM turn_requests WHERE game_id=? AND request_id=?", (game_id, request.request_id)).fetchone()
        if old:
            if old["payload"] != payload:
                raise HTTPException(409, "That request ID belongs to a different action. Use a new request ID.")
            if old["status"] in {"committed", "awaiting_confirmation", "needs_clarification"}:
                return True
            if old['status']=='cancelled':
                raise HTTPException(409,'This proposal was cancelled or replaced. Submit a new action.')
            if old["status"] == "pending":
                raise HTTPException(409, "This action is already being processed. Wait, then reload the save.")
            db.execute("UPDATE turn_requests SET status='pending' WHERE game_id=? AND request_id=?", (game_id, request.request_id))
        else:
            db.execute("INSERT INTO turn_requests VALUES (?,?,?,'pending')", (game_id, request.request_id, payload))
    return False


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/playtest")
def playtest():
    return FileResponse(ROOT / "web" / "playtest.html")


@app.get("/api/world")
def public_world():
    # Private NPC notes and the key never go to the browser.
    return {"title": WORLD["title"], "locations": {k: dict(name=w["locations"][k]["name"], title=w["title"]) for k,w in WORLDS.items()}, "items": {k:v for w in WORLDS.values() for k,v in w["items"].items() if k not in w.get("features", {})}, "mode": mode(), "app_version": APP_VERSION}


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
    with closing(database()) as db, db:
        db.execute("INSERT INTO games(id,state) VALUES (?,?)", (game_id, json.dumps(state)))
        Registry(db, WORLD["initial_state"]["location"], game_id).sync(state)
        db.execute("INSERT INTO messages(game_id,role,content) VALUES (?,?,?)", (game_id, "assistant", opening))
    return read_game(game_id)


@app.get("/api/games/{game_id}")
def get_game(game_id: str):
    return read_game(game_id)


@app.get("/api/games/{game_id}/debug-report")
def export_debug_report(game_id: str):
    game = read_game(game_id)
    with closing(database()) as db:
        attempts = [json.loads(r["data"]) for r in db.execute("SELECT data FROM debug_attempts WHERE game_id=? ORDER BY started_at,rowid", (game_id,))]
        events = [json.loads(r["data"]) for r in db.execute("SELECT data FROM state_events WHERE game_id=? ORDER BY revision,sequence", (game_id,))]
    report = redact({
        "format": "ai-storyteller-debug", "format_version": 1, "exported_at": utc_now(),
        "application": {"version": APP_VERSION, "mode": mode(), "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"), "rules_version": RULES_VERSION, "state_authority": "AI proposes typed requests; backend validates and resolves; narrator cannot write state"},
        "coverage_note": "Exact model requests and replies are available only for attempts made after the diagnostics update. Earlier turns still appear in the transcript and change log. No API authorization headers or environment files are included. Story text and private NPC notes are included.",
        "game": game, "world": WORLDS[game["state"]["location"]],
        "prompts": {"mechanics_contract": PROMPT, "interpreter": INTERPRETER_PROMPT, "narrator": NARRATOR_PROMPT},
        "attempts": attempts,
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


def retire_proposals(db, game_id, status, exclude=None):
    rows=db.execute("SELECT * FROM pending_actions WHERE game_id=? AND status IN ('awaiting_confirmation','needs_clarification')",(game_id,)).fetchall()
    for row in rows:
        if row['id']==exclude: continue
        db.execute('UPDATE pending_actions SET status=? WHERE id=?',(status,row['id']))
        payload=json.loads(row['payload'])
        source=db.execute('SELECT data FROM debug_attempts WHERE id=?',(payload['attempt_id'],)).fetchone()
        if source:
            attempt=json.loads(source['data'])
            attempt['status']=status
            stage(attempt['trace'],'Proposal closed','A revised input or changed save replaced this proposal. No pending effects were applied.',status=status)
            save_attempt(attempt,db)
        request_id=payload['request'].get('request_id')
        if request_id:
            db.execute("UPDATE turn_requests SET status='cancelled' WHERE game_id=? AND request_id=? AND status!='committed'",(game_id,request_id))


def turn_context(game_id):
    """Load a bounded conversation and discoveries without replaying diagnostic blobs."""
    with closing(database()) as db:
        db.execute("BEGIN")
        row = db.execute("SELECT state,revision,summary FROM games WHERE id=?", (game_id,)).fetchone()
        if row is None:
            raise HTTPException(404,"Game not found.")
        state = json.loads(row["state"])
        if state["location"] not in WORLDS:
            raise HTTPException(409,"This save uses an earlier map. Start a new game.")
        recent = db.execute("SELECT role,content FROM messages WHERE game_id=? ORDER BY id DESC LIMIT ?",
                            (game_id,WINDOW)).fetchall()
        scene_turns = db.execute("""SELECT outcomes FROM turn_changes WHERE game_id=?
            ORDER BY revision DESC LIMIT ?""", (game_id, WINDOW//2)).fetchall()
        discoveries = db.execute("""SELECT outcomes FROM turn_changes
                                    WHERE game_id=? AND instr(outcomes,'"discoveries"')>0""",(game_id,))
        return {"state":state, "revision":row["revision"], "summary":row["summary"],
                "scene_turns":[json.loads(r["outcomes"]) for r in scene_turns],
                "messages":[dict(m) for m in reversed(recent)],
                "change_log":[{"outcomes":json.loads(r["outcomes"])} for r in discoveries]}


def run_turn(game_id, request, confirmed=None):
    game = read_game(game_id) if request.intent=="inspect" or is_inspection(request.action) else turn_context(game_id)
    started = time.monotonic()
    trace = {"playtest":True} if request.playtest else {}
    inspect = confirmed is None and (request.intent == "inspect" or is_inspection(request.action))
    if not inspect and confirmed is None and reserve_request(game_id, request):
        return {**read_game(game_id), "request_replayed": True}
    attempt = {
        "id": str(uuid4()), "game_id": game_id, "app_version": APP_VERSION,
        "mode": mode(), "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b") if mode() == "groq" else None,
        "started_at": utc_now(), "status": "pending", "kind": "inspection" if inspect else "confirmation" if confirmed else "story",
        "requested_revision": request.revision, "target_turn": None if inspect else request.revision + 1,
        "request": request.model_dump(), "state_before": game["state"],
        "summary_before": game["summary"], "trace": trace,
    }
    if confirmed: attempt['parent_attempt']=confirmed['attempt_id']
    stage(trace,'1. Read current input',request.action,data={'revision':request.revision,'actor':'player','kind':attempt['kind']})
    save_attempt(attempt)

    def finish(status, state_after=None, summary_after=None, error=None, db=None):
        attempt.update(status=status, finished_at=utc_now(), duration_ms=round((time.monotonic()-started)*1000))
        attempt['state_after']=game['state'] if state_after is None else state_after
        attempt['summary_after']=game['summary'] if summary_after is None else summary_after
        if error is not None: attempt['error']=error
        def write(connection):
            save_attempt(attempt,connection)
            request_status='committed' if status=='committed' else status if status in {'awaiting_confirmation','needs_clarification'} else 'failed'
            if confirmed and status!='committed': request_status='awaiting_confirmation' if status!='conflict' else 'cancelled'
            if request.request_id and not inspect:
                connection.execute('UPDATE turn_requests SET status=? WHERE game_id=? AND request_id=?',(request_status,game_id,request.request_id))
            if confirmed:
                pending_status='committed' if status=='committed' else 'stale' if status=='conflict' else 'awaiting_confirmation'
                connection.execute('UPDATE pending_actions SET status=? WHERE id=?',(pending_status,confirmed['pending_id']))
                if status in {'committed','conflict'}:
                    source=connection.execute('SELECT data FROM debug_attempts WHERE id=?',(confirmed['attempt_id'],)).fetchone()
                    if source:
                        original=json.loads(source['data'])
                        original['status']='confirmed' if status=='committed' else 'stale'
                        stage(original['trace'],'Player confirmation','The approved execution is linked in the backlog.' if status=='committed' else 'The save changed before the approved requests could commit.',data={'execution_attempt':attempt['id']})
                        save_attempt(original,connection)
        if db is None:
            with closing(database()) as connection, connection: write(connection)
        else: write(db)

    try:
        if game['revision']!=request.revision:
            raise HTTPException(409,'This save changed. Reload before continuing.')
        if inspect:
            reply=explain_saved_state(game)
            trace['inspection_reply']=reply
            stage(trace,'Read-only stats inspection',reply)
            finish('inspection_complete')
            return {**read_game(game_id),'inspection_reply':reply}
        known = known_features(game)
        here = game["state"]["location"]
        with closing(database()) as db:
            db.execute("BEGIN")
            if db.execute("SELECT revision FROM games WHERE id=?", (game_id,)).fetchone()[0] != request.revision:
                raise HTTPException(409,"This save changed. Reload before continuing.")
            scene = Registry(db, WORLDS[here]["initial_state"]["location"], game_id).get_relevant_context(
                WORLDS[here], game["state"], request.action)
            if request.action.lower().startswith("/reaction "):
                game["reactions"] = reaction_options(db,game_id,scene,game["state"])
            scene["_situation"] = situation.recall(db,game_id,situation.scope(scene,game["state"],known),action=request.action)
            if not confirmed and mode() == "groq":
                scene["_views"] = {n["id"]:view for n in scene.get("npcs", []) if n.get("agency")
                    and (view := experience.recall(db, game_id, n["id"]))}
        memory=Memory(scene,game["state"],known,game["messages"])
        if scene.get("_situation"):
            scene["_situation"] = [s for s in scene["_situation"] if memory.consistent_with_backend(s["detail"])]
        scene["_props"] = {item_key(s["prop"]["name"]):s["prop"] for s in scene.get("_situation", [])
                           if "prop" in s}
        scene["_reserved_items"] = reserved(WORLDS[here])
        scene["_player_claims"] = player_claims(memory.history)
        local_prose = []
        for text, outcomes in zip(reversed(memory.narration),game.get("scene_turns", [])):
            if any(o.get("command",{}).get("type")=="move" for o in outcomes):
                break
            if not any(o["status"]=="blocked" for o in outcomes):
                local_prose.append(text)
        scene["_local_prose"] = local_prose[::-1]
        physics_world={**scene,'_recent_narration':local_prose[::-1],
                       '_player_introduced':memory.introduced,'_facts':memory.facts}
        trace["memory_sources"]=memory.sources
        if confirmed:
            decision=confirmed['decision']
            trace['interpretation']=decision
            stage(trace,'2. Use player-approved interpretation','Loaded the stored requests; the AI was not asked to interpret them again.',data={'source_attempt':confirmed['attempt_id']})
            stage(trace,'3. Filled request blueprints','These are the exact requests approved by the player.',items=decision['request_labels'],data=decision['commands'])
        else:
            with closing(database()) as db, db: retire_proposals(db,game_id,'superseded')
            decision=interpret_action(request.action,game,scene,call_model,trace,mode(),memory)
        if decision.get('obstacles'):
            # Keep the whole turn atomic, including after confirmation.
            resolution=Resolution(game['state'],decision['obstacles'],[])
        elif decision.get('narrative_only'):
            resolution=Resolution(game['state'],[{
                'status':'narrative_only',
                'message':'The attempt has no lasting effect.' if decision['unmodelled'] else 'No mechanical changes.',
                'unresolved_effects':decision['unmodelled']
            }],[])
        elif decision['commands'] is None:
            resolution=resolve_action(game['state'],request.action,scene)
        else:
            resolution=resolve_commands(game['state'],decision['commands'],physics_world,decision.get('consequence_proposals'),
                                        decision.get('modifier_proposals'),request.action)
        if decision.get("source") == "story direction" and resolution.events:
            outcome = resolution.outcomes[0]
            outcome["message"] = outcome["discretionary"] = outcome["command"]["intent"]
            resolution.events[0]["message"] = outcome["message"]
        elif not decision.get('unmodelled') and not any(o['status']=='blocked' for o in resolution.outcomes):
            discoveries=explored(scene,request.action,decision.get("discoveries", ()))
            discoveries.update(e['command']['target'] for e in resolution.events
                               if e['command']['type'] in ('apply_force','pickup','throw')
                               and e['command']['target'] in scene.get('features',{}))
            if discoveries-known:
                resolution.outcomes[0]['discoveries']=sorted(discoveries-known)
                current_features = features_for(scene, resolution.state)
                details = [current_features[k]["touch"] for k in sorted(discoveries-known)
                           if current_features.get(k, {}).get("touch")]
                if details and all(
                        event["command"]["type"] == "observe" for event in resolution.events):
                    resolution.outcomes[0]["message"] = " ".join(details)
                    resolution.outcomes[0]["discretionary"] = resolution.outcomes[0]["message"]
            if decision.get('sensory'):
                resolution.outcomes[0].update(message=decision['sensory'], discretionary=decision['sensory'],status='sensory')
        receipts=[]
        for outcome in resolution.outcomes:
            receipts.append(outcome['message'])
            if assessment := outcome.get('assessment'):
                receipts.extend(assessment['circumstances'])
                receipts.append(f"Force {assessment['force']} against resistance {assessment['resistance']}")
        stage(trace,'4. Backend validation','Validated types, costs, ownership, available resources and batch rules. This is a preview until the turn commits.',items=receipts,data={'outcomes':resolution.outcomes,'preview_changes':describe_changes(game['state'],resolution.state)})
        checks=[]
        for number, proposals in enumerate(decision.get('consequence_proposals',[]),1):
            for proposal in proposals:
                checks.append(f"Action {number} proposed {proposal['kind']}: {proposal['reason']}")
        for outcome in resolution.outcomes:
            for effect in outcome.get('consequences',[]):
                checks.append(f"Action {outcome['action_number']} · {effect['kind']} · {effect['status']} · {effect['message']}")
        stage(trace,'4a. Assess consequences','Provisional results only. The backend checks each action before saving.' if resolution.events else 'No executable action resolved. No secondary effects.',items=checks or ['No additional effects identified.'])
        reviews=[]
        for outcome in resolution.outcomes:
            if 'modifier_review' not in outcome:
                continue
            review=outcome['modifier_review']
            prefix=f"Action {outcome['action_number']}"
            if force := outcome.get("force_review"):
                reviews.append(f"{prefix} force {force['base']} {force['adjustment']:+d} = {force['final']}")
                for check in force["checks"]:
                    status = "Accepted" if check["accepted"] else "Rejected"
                    reviews.append(f"{prefix} force {status} | {check['evidence']} | {check['justification']} | {check['reason']}")
            for check in review['checks']:
                status='Accepted' if check['accepted'] else 'Rejected'
                reviews.append(f"{prefix} damage {status} | {check['evidence']} | {check['justification']} | {check['reason']}")
            if not review['checks']:
                reviews.append(f"{prefix} · No damage modifier proposed.")
            if review['base']:
                reviews.append(f"{prefix} · Base damage {review['base']} HP · adjustment {review['adjustment']:+d} · final damage {review['final']} HP")
        if reviews:
            stage(trace,'4b. Review modifiers','Force and damage after reviewing circumstances and resources.',items=reviews)
        if resolution.chains:
            stage(trace,'4c. Request chains',
                  'Provisional execution order. Only a successful save commits the results.' if resolution.events
                  else 'Rolled back. No changes from this chain were applied.')
            trace['stages'][-1]['tree']=resolution.chains
        if confirmed is None and decision['decision']!='execute':
            pending_id=str(uuid4())
            pending_status='needs_clarification' if decision['decision']=='clarify' else 'awaiting_confirmation'
            payload={'request':request.model_dump(),'attempt_id':attempt['id'],'source_input':request.action,'decision':decision,'commands':decision['commands'],'request_labels':decision['request_labels'],'question':decision['question'],'preview_changes':describe_changes(game['state'],resolution.state)}
            stage(trace,'5. Intent decision',decision['question'] or 'Please confirm these proposed actions.',status=pending_status)
            with closing(database()) as db, db:
                db.execute('BEGIN IMMEDIATE')
                current=db.execute('SELECT revision FROM games WHERE id=?',(game_id,)).fetchone()
                if current['revision']!=request.revision: raise HTTPException(409,'The save changed while interpreting. Please reload.')
                retire_proposals(db,game_id,'superseded')
                db.execute('INSERT INTO pending_actions VALUES (?,?,?,?,?,?)',(pending_id,game_id,request.revision,pending_status,utc_now(),json.dumps(payload)))
                finish(pending_status,db=db)
            return read_game(game_id)
        stage(trace,'5. Intent decision','Player confirmation authorizes these stored requests.' if confirmed else 'No unresolved intent or missing request fields. Proceed to resolution.')
        stage(trace,'6. Resolve backend effects','The rules calculated the following changes. They remain provisional until narration and the save succeed.',items=[o['message'] for o in resolution.outcomes],data=describe_changes(game['state'],resolution.state))
        save_attempt(attempt)
        starting_scene = scene
        if mode() == "groq" and scene.get("npcs"):
            starting_scene = {**scene, "_scene_history":scene_history(memory.history,game.get("scene_turns", []))}
        destination = resolution.state["location"]
        visible = known | {k for o in resolution.outcomes for k in o.get("discoveries", [])}
        if destination != here or ("_zone" in scene and resolution.state!=game["state"]):
            with closing(database()) as db:
                scene = Registry(db,WORLDS[destination]["initial_state"]["location"],game_id).get_relevant_context(
                    WORLDS[destination],resolution.state,request.action)
        if destination != here:
            resolution.outcomes[-1]["message"] += " " + scene["locations"][destination]["description"]
            resolution.outcomes[-1]["discretionary"] = resolution.outcomes[-1]["message"]
        view = IdentityView(WORLDS[destination], resolution.state)
        aliases = {}
        if mode() == "groq" and not any(o["status"]=="blocked" for o in resolution.outcomes):
            entities = situation.scope(scene,resolution.state,visible)
            aliases = {view.text(k):k for k in sorted(entities)}
            if "_situation" not in scene or visible != known or resolution.state != game["state"]:
                with closing(database()) as db:
                    scene["_situation"] = situation.recall(db,game_id,entities)
            scene["_situation"] = [s for s in scene["_situation"] if "prop" not in s or
                                    item_key(s["prop"]["name"]) not in resolution.state["objects"]]
            scene["_situation_entities"] = sorted(entities)
        result=generate_turn(game['state'],game['summary'],request.action,trace=trace,resolution=resolution,known=known,history=memory.history,scene=scene,starting_scene=starting_scene)
        if result.scene_note and resolution.outcomes:
            resolution.outcomes[-1]["scene_note"] = result.scene_note
        if result.challenge_status and resolution.outcomes:
            resolution.outcomes[-1]["challenge_status"] = result.challenge_status
        if result.replies:
            resolution.outcomes[-1]['replies'] = result.replies
        # A resolved exchange has one author of mechanical effects. Prose cannot retry it.
        proposed = [] if any(map(zone.decided,resolution.outcomes)) else proposed_items(result,aliases)
        if proposed:
            count = len(resolution.events)
            for item in proposed:
                if item.recipient:
                    item.recipient = aliases.get(item.recipient,item.recipient)
            promote_items(resolution,proposed,result.narration,WORLDS[destination])
            stage(trace,"Item promotion",f"{len(resolution.events)-count} new items established.",
                  items=[e["message"] for e in resolution.events[count:]])
        new_state=resolution.state
        if new_state["objects"]:
            labels = {n["id"]:view.text(n["name"]) for n in scene.get("npcs",[])}
            for field,limit in (("narration",8000),("summary",1800)):
                old = getattr(result,field)
                checked = enforce_ownership(old,new_state,labels)
                if checked != old:
                    trace["continuity_fallback"] = "Restored saved object ownership or condition."
                    setattr(result,field,checked[:limit])
        trace["resolved_state"] = new_state
        changes=describe_changes(game['state'],new_state)
        trace['final_narration']=result.narration
        trace['resolved_changes']=changes
        stage(trace,'7. Narration received','The narrator described the result. The backend checked any proposed new items.',data={'narration':result.narration,'summary':result.summary})
        with closing(database()) as db, db:
            updated=db.execute('UPDATE games SET state=?,summary=?,revision=revision+1 WHERE id=? AND revision=?',(json.dumps(new_state),result.summary,game_id,request.revision))
            if updated.rowcount!=1: raise HTTPException(409,'Another turn finished first. Reload before continuing.')
            Registry(db, WORLDS[here]["initial_state"]["location"], game_id).sync(new_state, game["state"])
            db.executemany('INSERT INTO messages(game_id,role,content) VALUES (?,?,?)',[(game_id,'user',request.action),(game_id,'assistant',result.narration)])
            db.execute('INSERT INTO turn_changes(game_id,revision,action,changes,outcomes) VALUES (?,?,?,?,?)',(game_id,request.revision+1,request.action,json.dumps(changes),json.dumps(resolution.outcomes)))
            promoted = set(new_state["objects"]) - set(game["state"]["objects"])
            situation.retire_props(db,game_id,here,promoted)
            if aliases and proposed and not any(o["status"]=="blocked" for o in resolution.outcomes):
                remaining = situation.UPDATE_LIMIT - len(result.situation_updates)
                incidental = situation.incidental_updates(proposed,result.narration,view.text(destination))
                result.situation_updates.extend(list(incidental)[:remaining])
            if aliases and result.situation_updates:
                scene["_reserved_items"] = reserved(WORLDS[destination])
                count = situation.apply(db,game_id,request.revision+1,result.situation_updates,
                                        scene["_situation"],
                                        aliases,scene,visible,view,new_state,result.narration)
                stage(trace,"Situation memory",f"{count} temporary narrative updates saved.",
                      data=view.project(situation.recall(db,game_id,set(aliases.values()))))
            experience.commit_encounters(db, game_id, request.revision+1, starting_scene, resolution, decision, result.reflections)
            event_request=request.request_id or attempt['id']
            for index,event in enumerate(resolution.events):
                data={**event,'id':f'{game_id}:{event_request}:{index}','revision':request.revision+1,'request_id':event_request,'sequence':index}
                db.execute('INSERT INTO state_events VALUES (?,?,?,?,?,?)',(data['id'],game_id,request.revision+1,event_request,index,json.dumps(data)))
            retire_proposals(db,game_id,'stale',exclude=confirmed['pending_id'] if confirmed else None)
            finish('committed',state_after=new_state,summary_after=result.summary,db=db)
    except HTTPException as exc:
        finish('conflict' if exc.status_code==409 else 'rejected',error={'type':'HTTPException','status':exc.status_code,'message':str(exc.detail)})
        raise
    except ModelError as exc:
        finish('model_error',error={'type':type(exc).__name__,'message':str(exc)})
        raise HTTPException(502,str(exc)) from exc
    except ValueError as exc:
        finish('validation_error',error={'type':type(exc).__name__,'message':str(exc)})
        raise HTTPException(422,f'Turn rejected: {exc} No changes were saved.') from exc
    except Exception as exc:
        finish('internal_error',error={'type':type(exc).__name__,'message':str(exc)})
        raise
    return read_game(game_id)


@app.post('/api/games/{game_id}/turn')
def play_turn(game_id: str, request: TurnRequest):
    return run_turn(game_id,request)


class PendingDecision(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    decision: Literal['confirm','cancel']


@app.post('/api/games/{game_id}/pending/{pending_id}')
def decide_pending(game_id: str, pending_id: str, decision: PendingDecision):
    game=read_game(game_id)
    with closing(database()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT * FROM pending_actions WHERE id=? AND game_id=?',(pending_id,game_id)).fetchone()
        if row is None: raise HTTPException(404,'Pending action not found.')
        payload=json.loads(row['payload'])
        if row['status']=='committed' and decision.decision=='confirm': return {**read_game(game_id),'request_replayed':True}
        if decision.decision=='cancel':
            if row['status']=='processing': raise HTTPException(409,'This confirmed action is already being processed.')
            if row['status']=='committed': raise HTTPException(409,'An already saved action cannot be cancelled.')
            db.execute("UPDATE pending_actions SET status='cancelled' WHERE id=?",(pending_id,))
            source=db.execute('SELECT data FROM debug_attempts WHERE id=?',(payload['attempt_id'],)).fetchone()
            if source:
                original=json.loads(source['data']); original['status']='cancelled'
                stage(original['trace'],'Player decision','The player cancelled the proposal. No game values changed.',status='cancelled')
                save_attempt(original,db)
            if payload['request'].get('request_id'):
                db.execute("UPDATE turn_requests SET status='cancelled' WHERE game_id=? AND request_id=?",(game_id,payload['request']['request_id']))
        else:
            if row['status']!='awaiting_confirmation': raise HTTPException(409,'This proposal needs revision, is stale, or is already being processed.')
            actual_revision=db.execute('SELECT revision FROM games WHERE id=?',(game_id,)).fetchone()['revision']
            if row['revision']!=actual_revision:
                db.execute("UPDATE pending_actions SET status='stale' WHERE id=?",(pending_id,))
                source=db.execute('SELECT data FROM debug_attempts WHERE id=?',(payload['attempt_id'],)).fetchone()
                if source:
                    original=json.loads(source['data']); original['status']='stale'; save_attempt(original,db)
                if payload['request'].get('request_id'):
                    db.execute("UPDATE turn_requests SET status='cancelled' WHERE game_id=? AND request_id=?",(game_id,payload['request']['request_id']))
                stale=True
            else:
                db.execute("UPDATE pending_actions SET status='processing' WHERE id=?",(pending_id,))
                stale=False
    if decision.decision=='cancel': return read_game(game_id)
    if stale: raise HTTPException(409,'The save changed. This proposal is stale; submit a new action.')
    confirmed={**payload,'pending_id':pending_id}
    return run_turn(game_id,TurnRequest.model_validate(payload['request']),confirmed=confirmed)
