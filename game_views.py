"""Consistent player-facing snapshots. Gameplay and exports share the same projection."""
import json

import action_book
import player_events
import situation
import zone
from diagnostics import APP_VERSION, readable_attempt
from identity import IdentityView
from perception import known_features
from registry import Registry
from scene_context import Scene
from memory import WINDOW
from settings import WORLDS, mode
from storage import discoveries, load_save, messages, transaction

RECENT_TURNS = 12
RECENT_ATTEMPTS = 4


def _pending(db, game_id):
    row = db.execute("""SELECT * FROM pending_actions WHERE game_id=?
        AND status IN ('awaiting_confirmation','needs_clarification','processing')
        ORDER BY created_at DESC,rowid DESC LIMIT 1""", (game_id,)).fetchone()
    if not row:
        return None
    payload = json.loads(row["payload"])
    public = ("question", "request_labels", "commands", "preview_changes", "source_input")
    return {**{k: payload.get(k) for k in public},
            "id": row["id"], "revision": row["revision"], "status": row["status"]}


def _log(db, game_id, limit):
    rows = db.execute("""SELECT revision,action,changes,outcomes FROM turn_changes
        WHERE game_id=? ORDER BY revision DESC LIMIT ?""", (game_id, limit)).fetchall()
    return [dict(revision=r["revision"], action=r["action"], changes=json.loads(r["changes"]),
                 outcomes=json.loads(r["outcomes"])) for r in reversed(rows)]


def snapshot(db, game_id, *, recent=False, raw_attempts=None):
    game = load_save(db, game_id)
    state = game["state"]
    world = WORLDS[state["location"]]
    room = world
    if "_zone" in world:
        room = Registry(db, world["initial_state"]["location"], game_id).get_relevant_context(world, state, "")
    pending = _pending(db, game_id)
    log = _log(db, game_id, RECENT_TURNS if recent else -1)
    story = messages(db, game_id, 2 * RECENT_TURNS + 1 if recent else -1)
    # Keep the opening when it fits. Otherwise begin with a complete player/story pair.
    trimmed = recent and game["revision"] > RECENT_TURNS
    if trimmed:
        story = story[-2 * RECENT_TURNS:]
    rows = db.execute("""SELECT data FROM debug_attempts WHERE game_id=?
        ORDER BY started_at DESC,rowid DESC LIMIT ?""",
        (game_id, RECENT_ATTEMPTS + 1 if recent else -1)).fetchall()
    if recent and len(rows) > RECENT_ATTEMPTS:
        rows.pop()
        trimmed = True
    attempts = [json.loads(row[0]) for row in reversed(rows)]
    if raw_attempts is not None:
        raw_attempts.extend(attempts)
    known = known_features({"state": state, "discoveries": discoveries(db, game_id)})
    names = {**room["items"], **{k: v["name"] for k, v in state.get("objects", {}).items()}}
    reactions = [] if pending else zone.reaction_options(log[:-4:-1], room, state)
    entries = situation.recall(db, game_id, situation.scope(room, state, known))
    local = Scene.from_history(room, state, known, story[-WINDOW:],
                               [r["outcomes"] for r in reversed(log[-(WINDOW // 2):])], entries)
    result = {
        **game, "messages": story, "change_log": log, "last_changes": log[-1] if log else None,
        "backlog": [readable_attempt(a) for a in attempts], "pending_action": pending,
        "mode": mode(), "app_version": APP_VERSION,
        "journal": player_events.page(db, game_id, game["revision"] + 1),
        "item_names": {k: names[k] for k in state["inventory"] if k in names},
        "surroundings": zone.surroundings(state, known, room),
        "shortcuts": [dict(action=s["action"], label=s["label"]) for s in zone.shortcuts(state, room)],
        "reactions": [c["intent"] for c in reactions],
        "action_book": action_book.catalog(local, state).public(),
    }
    if trimmed:
        result["has_older_history"] = True
    arrival = next((row["revision"] for row in reversed(log) if "location" in row["changes"]), 0)
    result["action_book"]["first_turn"] = max(arrival, game["revision"] - WINDOW // 2 + 1)
    return IdentityView(world, state).project(result)


def read_game(game_id, *, recent=False):
    with transaction() as db:
        return snapshot(db, game_id, recent=recent)
