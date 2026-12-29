"""Bounded, save-local narrative context. No write access to game state."""
import json
import re
from objects import Prop, item_key, eligible, observed
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from perception import visible_world, clean_history

CONTEXT_LIMIT = 8
SAVE_LIMIT = 64
UPDATE_LIMIT = 4


class Update(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", str_strip_whitespace=True)
    operation: Literal["add", "update", "remove"]
    id: int | None = Field(default=None, gt=0, le=2**63-1)
    entities: list[str] | None = Field(default=None, min_length=1, max_length=4)
    prop: Prop | None = None
    detail: str | None = Field(default=None, min_length=1, max_length=160)


def proposals(value):
    """Ignore bad optional entries individually without losing the story turn."""
    valid = []
    for raw in value[:UPDATE_LIMIT] if isinstance(value, list) else ():
        try:
            proposal = Update.model_validate(raw)
        except ValidationError:
            continue
        if proposal.operation == "add":
            if proposal.id is not None or not proposal.entities or not proposal.detail:
                continue
        elif proposal.operation == "update":
            if not proposal.id or not proposal.detail:
                continue
        elif not proposal.id or proposal.entities or proposal.detail or proposal.prop:
            continue
        valid.append(proposal)
    return valid


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS situations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        game_id TEXT NOT NULL REFERENCES games(id) ON DELETE CASCADE,
        detail TEXT NOT NULL, revision INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS situation_props (
        situation_id INTEGER PRIMARY KEY REFERENCES situations(id) ON DELETE CASCADE,
        game_id TEXT NOT NULL, location TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL,
        UNIQUE(game_id,location,name))""")
    db.execute("CREATE INDEX IF NOT EXISTS situations_game ON situations(game_id,revision,id)")
    db.execute("""CREATE TABLE IF NOT EXISTS situation_entities (
        situation_id INTEGER REFERENCES situations(id) ON DELETE CASCADE,
        entity TEXT NOT NULL, PRIMARY KEY(situation_id,entity)) WITHOUT ROWID""")


def scope(scene, state, known):
    here = state["location"]
    held = set(state["inventory"])
    visible = visible_world(scene, known | held)
    ids = {"player", here, *held, *visible.get("features", {})}
    ids.update(n["id"] for n in scene.get("npcs", []) if n["location"] == here)
    ids.update(key for key, obj in state.get("objects", {}).items() if obj["location"] == here)
    ids.update(key for key in visible.get("items", {}) if state["item_owners"].get(key) in ids)
    ids.update(key for key, owner in state["item_owners"].items() if owner == "floor"
               and state.get("floor_locations", {}).get(key, here) == here and key in visible["items"])
    return ids


def retire_props(db,game,location,keys):
    for key in keys:
        db.execute("""DELETE FROM situations WHERE game_id=? AND id IN
            (SELECT situation_id FROM situation_props WHERE game_id=? AND location=? AND name=?)""",
            (game,game,location,key))


def recall(db, game, entities, limit=CONTEXT_LIMIT, action=""):
    rows = db.execute("""SELECT s.id,s.detail,e.entity,p.data FROM situations s
        LEFT JOIN situation_props p ON p.situation_id=s.id
        JOIN situation_entities e ON e.situation_id=s.id WHERE s.game_id=?
        ORDER BY s.revision DESC,s.id DESC,e.entity""", (game,))
    entries = {}
    for key, detail, entity, prop in rows:
        entries.setdefault(key, dict(id=key, detail=detail, entities=[]))["entities"].append(entity)
        if prop:
            entries[key]["prop"] = json.loads(prop)
    local = [entry for entry in entries.values() if entities.issuperset(entry["entities"])]
    if action:
        local.sort(key=lambda e: not ("prop" in e and e["prop"]["name"].casefold() in action.casefold()))
    return local[:limit]


def incidental_updates(items, narration, room):
    """Keep incidental floor proposals from older narrators in the room's soft context."""
    for item in items:
        if item.placement != "floor":
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n", narration):
            if observed(item.name,sentence) and len(sentence)<=160:
                try:
                    prop = Prop(name=item.name,material=item.material)
                except ValidationError:
                    break
                yield Update(operation="add",entities=[room],detail=sentence,prop=prop)
                break


def apply(db, game, revision, updates, current, aliases, world, known, view, state=None, narration=''):
    """Edit only shown IDs. The caller has already won the revision check."""
    shown = {entry["id"]:entry for entry in current}
    existing = {row["id"]:row for row in recall(db,game,set(aliases.values()),SAVE_LIMIT)}
    changed = 0
    for patch in updates:
        old = shown.get(patch.id)
        if patch.operation != "add" and (not old or patch.id not in existing):
            continue
        if patch.operation == "remove":
            db.execute("DELETE FROM situations WHERE game_id=? AND id=?", (game,patch.id))
            del shown[patch.id]
            del existing[patch.id]
            changed += 1
            continue
        if patch.entities:
            if any(entity not in aliases for entity in patch.entities):
                continue
            links = sorted({aliases[e] for e in patch.entities})
        else:
            links = old["entities"]
        prop = patch.prop
        if old and old.get("prop") and not prop:
            continue  # Change the whole descriptor together, or remove it.
        if prop:
            if not state or links != [state["location"]] or not eligible(prop.name,world,state):
                continue
            if not observed(prop.name,narration) or not observed(prop.name,patch.detail):
                continue
            name = item_key(prop.name)
            if old and (not old.get("prop") or item_key(old["prop"]["name"])!=name):
                continue
            if not old and any("prop" in row and item_key(row["prop"]["name"])==name for row in existing.values()):
                continue
        detail = " ".join(view.text(patch.detail).split())
        if not detail or len(detail)>160 or clean_history(detail,world,known) != detail:
            continue
        if any(row["detail"].casefold() == detail.casefold() and sorted(row["entities"]) == links
               for row in existing.values()):
            continue
        if old:
            key = patch.id
            db.execute("UPDATE situations SET detail=?,revision=? WHERE game_id=? AND id=?",
                       (detail,revision,game,key))
            db.execute("DELETE FROM situation_entities WHERE situation_id=?", (key,))
            del shown[key]
        else:
            key = db.execute("INSERT INTO situations(game_id,detail,revision) VALUES(?,?,?)",
                             (game,detail,revision)).lastrowid
        existing[key] = dict(detail=detail,entities=links)
        if prop:
            data = view.project(prop.model_dump())
            existing[key]["prop"] = data
            db.execute("INSERT OR REPLACE INTO situation_props VALUES (?,?,?,?,?)",
                       (key,game,state["location"],name,json.dumps(data)))
        db.executemany("INSERT INTO situation_entities VALUES(?,?)", [(key,e) for e in links])
        changed += 1
    if changed:
        db.execute("""DELETE FROM situations WHERE id IN (SELECT id FROM situations WHERE game_id=?
            ORDER BY revision DESC,id DESC LIMIT -1 OFFSET ?)""", (game,SAVE_LIMIT))
    return changed
