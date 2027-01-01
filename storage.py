"""SQLite schema, save upgrades and revision-consistent gameplay reads."""
import json
import os
import sqlite3
from contextlib import closing, contextmanager

import player_events
import situation
from memory import WINDOW
from registry import Registry, import_world, install
from relationships import migrate_attachments
from rules import upgrade_state
from settings import ROOT, WORLDS


class SaveError(Exception):
    def __init__(self, status, detail):
        self.status = status
        super().__init__(detail)


def database():
    connection = sqlite3.connect(os.getenv("STORYTELLER_DB", str(ROOT / "storyteller.sqlite3")), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


@contextmanager
def transaction(*, write=False):
    """One snapshot. Never hold this open across a provider call."""
    with closing(database()) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def initialize():
    with closing(database()) as db, db:
        _create_schema(db)
        db.execute("BEGIN IMMEDIATE")
        install(db)
        situation.install(db)
        _install_indexes(db)
        player_events.install(db, WORLDS)
        for world_id, definition in WORLDS.items():
            if world_id == definition["initial_state"]["location"]:
                import_world(db, world_id, definition)
        for row in db.execute("SELECT id,state FROM games").fetchall():
            _upgrade_save(db, row["id"], json.loads(row["state"]))


def _create_schema(db):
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
            outcomes TEXT NOT NULL DEFAULT '[]',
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
        CREATE TABLE IF NOT EXISTS narration_retries (
            game_id TEXT PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
            revision INTEGER NOT NULL, model TEXT NOT NULL, prompt_id TEXT NOT NULL,
            attempt_id TEXT NOT NULL, proposal TEXT NOT NULL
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


def _upgrade_save(db, game_id, state):
    history = []
    if "item_owners" not in state:
        history = [dict(action=action, changes=json.loads(changes)) for action, changes in db.execute(
            "SELECT action,changes FROM turn_changes WHERE game_id=? ORDER BY revision", (game_id,))]
    upgraded = upgrade_state(state, history)
    definition = WORLDS.get(upgraded["location"])
    if not definition:
        return
    migrate_attachments(upgraded, definition)
    registry = Registry(db, definition["initial_state"]["location"], game_id)
    # Recover existing helper travel from the previous registry snapshot.
    if "actor_locations" not in upgraded:
        for npc in definition.get("npcs", []):
            agency = npc.get("agency", {})
            destination = agency.get("destination")
            if destination and npc["id"] in registry.get_location_contents(destination):
                upgraded.setdefault("actor_locations", {})[npc["id"]] = destination
                upgraded["flags"].setdefault(agency["agreement"], True)
    if upgraded != state or not db.execute(
            "SELECT 1 FROM game_entities WHERE game_id=? AND entity='player'", (game_id,)
    ).fetchone():
        registry.rebuild(upgraded)
    if upgraded != state:
        db.execute("UPDATE games SET state=? WHERE id=?", (json.dumps(upgraded), game_id))


def remember_discoveries(db, game_id, revision, outcomes):
    keys = {key for outcome in outcomes for key in outcome.get("discoveries", ())}
    if keys:
        db.executemany("""INSERT OR IGNORE INTO game_discoveries(game_id,entity,first_revision)
                          VALUES (?,?,?)""", [(game_id, key, revision) for key in keys])


def _install_indexes(db):
    """One atomic backfill from the original log, which stays intact."""
    db.execute("""CREATE INDEX IF NOT EXISTS active_proposals ON pending_actions(game_id,created_at)
                  WHERE status IN ('awaiting_confirmation','needs_clarification','processing')""")
    db.execute("""CREATE INDEX IF NOT EXISTS health_changes ON turn_changes(game_id, revision)
                  WHERE json_type(changes,'$.health') IS NOT NULL""")
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='game_discoveries'").fetchone():
        return
    db.execute("""CREATE TABLE game_discoveries (
        game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
        entity TEXT NOT NULL, first_revision INTEGER NOT NULL,
        PRIMARY KEY(game_id,entity)) WITHOUT ROWID""")
    for game_id, revision, raw in db.execute("""SELECT game_id,revision,outcomes FROM turn_changes
        WHERE instr(outcomes,'"discoveries"')>0 ORDER BY game_id, revision"""):
        remember_discoveries(db, game_id, revision, json.loads(raw))


def load_save(db, game_id):
    row = db.execute("SELECT * FROM games WHERE id=?", (game_id,)).fetchone()
    if row is None:
        raise SaveError(404, "Game not found.")
    state = json.loads(row["state"])
    if state["location"] not in WORLDS:
        raise SaveError(409, "This save uses an earlier map. Start a new game.")
    return {**dict(row), "state": state}


def discoveries(db, game_id):
    return {r[0] for r in db.execute(
        "SELECT entity FROM game_discoveries WHERE game_id=?", (game_id,))}


def messages(db, game_id, limit=-1):
    rows = db.execute("SELECT role,content FROM messages WHERE game_id=? ORDER BY id DESC LIMIT ?",
                      (game_id, limit)).fetchall()
    return [dict(m) for m in reversed(rows)]


def recent_turns(db, game_id, limit):
    rows = db.execute("""SELECT action,outcomes FROM turn_changes
                         WHERE game_id=? ORDER BY revision DESC LIMIT ?""", (game_id, limit))
    return [dict(action=r["action"], outcomes=json.loads(r["outcomes"])) for r in rows]


def load_context(db, game_id, *, inspect=False):
    game = load_save(db, game_id)
    if inspect:
        last = db.execute("""SELECT revision,changes FROM turn_changes
            WHERE game_id=? AND json_type(changes,'$.health') IS NOT NULL
            ORDER BY revision DESC LIMIT 1""", (game_id,)).fetchone()
        game["change_log"] = [dict(revision=last[0], changes=json.loads(last[1]))] if last else []
        return game
    game["discoveries"] = discoveries(db, game_id)
    game["messages"] = messages(db, game_id, WINDOW)
    game["recent"] = recent_turns(db, game_id, WINDOW // 2)
    return game


def turn_context(game_id):
    with transaction() as db:
        return load_context(db, game_id)


def require_revision(db, game_id, revision):
    row = db.execute("SELECT revision FROM games WHERE id=?", (game_id,)).fetchone()
    if not row or row[0] != revision:
        raise SaveError(409, "The save changed. Reload before continuing.")
