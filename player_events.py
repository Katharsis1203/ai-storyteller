"""Small, player-visible journal derived only from saved game changes."""
import json
import re

from actors import able
from identity import IdentityView, acquainted


REACTIONS = {
    "trust_up": "seems to trust you more.",
    "trust_down": "seems less willing to trust you.",
    "respect_up": "seems to have gained respect for you.",
    "respect_down": "seems to have lost respect for you.",
    "fear_up": "seems more afraid of you.",
    "fear_down": "seems less afraid of you.",
    "memory": "will remember this.",
}


def _people(world, state, changes, signals):
    flags = changes.get("flags", {})
    for npc in world.get("npcs", ()):
        key = npc["id"]
        label = npc["name"] if acquainted(npc, state) else npc.get("unknown_name", "the stranger")
        label = label[:1].upper() + label[1:]
        identity = changes.get("npc_state", {}).get(key, {})
        if (identity.get("after") or {}).get("acquainted") and not (identity.get("before") or {}).get("acquainted"):
            role = npc.get("unknown_name", "the stranger")
            yield "person", f"You learned {role}’s name — {label}."
        agency = npc.get("agency", {})
        hostile = flags.get(agency.get("hostility"))
        if hostile and bool(hostile["after"]) != bool(hostile["before"]):
            yield "warning" if hostile["after"] else "person", label + (
                " turned hostile." if hostile["after"] else " calmed down.")
        if flags.get(agency.get("agreement"), {}).get("after"):
            yield "person", f"{label} agreed to help."
        if flags.get(agency.get("permission"), {}).get("after"):
            item = world.get("items", {}).get(agency.get("controls"))
            if item:
                yield "person", f"{label} gave you permission to take the {item}."
        if key in signals and agency and able(npc, state):
            yield "person", f"{label} {REACTIONS[signals[key]]}"


def _items(world, state, changes, outcomes):
    """An item is reported once, even if several requests handled it this turn."""
    names = world.get("items", {})
    objects = state.get("objects", {})
    features = world.get("features", {})

    def name(key):
        prior = changes.get("objects", {}).get(key, {}).get("before") or {}
        return (objects.get(key, {}).get("name") or prior.get("name") or
                names.get(key) or features.get(key, {}).get("name"))

    reported = set()
    for field, kind, verb in (("added_items", "gain", "added to inventory"),
                              ("removed_items", "loss", "removed from inventory")):
        for key in changes.get(field, ()):
            if label := name(key):
                reported.add(key)
                if objects.get(key, {}).get("condition") == "broken":
                    yield "loss", f"{label} broke."
                elif state.get("item_owners", {}).get(key) == "consumed":
                    yield "loss", f"{label} used up."
                else:
                    yield kind, f"{label} {verb}."
    for key, change in changes.get("objects", {}).items():
        if key not in reported and (change["after"] or {}).get("condition") == "broken" and name(key):
            yield "loss", f"{name(key)} broke."
            reported.add(key)
        wear = (change["after"] or {}).get("properties", {}).get("wear")
        if wear and wear != (change["before"] or {}).get("properties", {}).get("wear") and name(key):
            yield "world", f"{name(key)} is now {wear}."
    for outcome in outcomes:
        for edge in outcome.get("relationships", ()):
            key = edge["object"]
            if key not in reported and "attached_to" in edge["from"] and name(key):
                yield "world", f"{name(key)} came loose."
                reported.add(key)
    found = {k for o in outcomes for k in o.get("discoveries", ())} - reported
    labels = [name(k) for k in sorted(found) if name(k)]
    if labels:
        yield "discovery", "Discovered " + ", ".join(labels) + "."
    for key in sorted(found):
        if not name(key) and (detail := features.get(key, {}).get("touch")):
            yield "discovery", detail


def _health_text(amount, outcome, action):
    """Explain the saved health delta, never the proposed or pre-modifier damage."""
    cmd = outcome.get("command", {})
    kind = cmd.get("type")
    if amount > 0:
        cause = {"hearth_rest": " by resting at the hearth", "use_leaf": " using a healing leaf"}
        return f"You recovered {amount} HP{cause.get(kind, '')}."

    cause = {"stub_toe": "You stubbed your toe", "paper_cut": "You got a paper cut",
             "hot_kettle": "You burned yourself on the kettle"}.get(kind)
    if kind == "apply_force" and outcome.get("assessment", {}).get("source") != "actor":
        target = cmd.get("target", "").replace("_", " ")
        method = cmd.get("method")
        verb = {"strike": "striking", "charge": "charging into", "pull": "pulling on",
                "push": "pushing against", "bend": "bending"}.get(method)
        if method == "strike" and not cmd.get("tool"):
            # A bare strike could also be a kick. Use a more specific verb only
            # when the submitted words match the resolved target.
            hit = re.search(r"\b(punch|kick)(?:ing|ed)?\s+(?:the |a )?(?:cell )?"
                            + re.escape(target) + r"\b", action, re.I)
            if hit:
                verb = hit[1].lower() + "ing"
        if verb and target:
            cause = f"You hurt yourself {verb} the {target}"
    elif kind == "injury":
        verb = "scraped against" if cmd.get("cause") == "abrasion" else "hit"
        cause = f"You {verb} the {cmd['surface']}"
    elif kind == "social" and cmd.get("response") == "strike":
        cause = "You were struck"
    elif kind == "pickup":
        cause = "You hurt yourself picking up the item"
    elif kind == "extract":
        cause = f"You hurt yourself gathering {cmd['name']}"
    return f"{cause}, taking {-amount} damage." if cause else f"You took {-amount} damage."


def _amounts(changes, outcomes, action):
    def difference(delta):
        return delta["after"] - delta["before"] if delta else 0

    for field in ("health", "silver"):
        total = difference(changes.get(field))
        parts = [(difference(o.get("changes", {}).get(field)), o) for o in outcomes]
        # Older records can lack per-action deltas. Never attribute a net
        # change to a guessed action when the amounts do not reconcile.
        if sum(n for n, _ in parts) != total:
            parts = [(total, outcomes[0] if len(outcomes) == 1 else {})]
        for amount, outcome in parts:
            if not amount:
                continue
            if field == "health":
                text = _health_text(amount, outcome, action)
            elif amount < 0:
                cmd = outcome.get("command", {})
                text = f"You spent {-amount} silver"
                if cmd.get("type") == "buy":
                    count, product = cmd["quantity"], cmd["product"]
                    text += f" on a {product}" if count == 1 else f" on {count} {product}s"
                text += "."
            else:
                text = f"You received {amount} silver."
            yield {"kind": "gain" if amount > 0 else "loss", "text": text}


def _changes(world, state, changes, outcomes, signals):
    yield from _people(world, state, changes, signals)
    yield from _items(world, state, changes, outcomes)
    for outcome in outcomes:
        # Only public mechanism effects. Support, tools and unchanged states are not news.
        if outcome.get("changes", {}).get("flags"):
            effects = [e for e in outcome.get("events", ()) if e.get("kind") == "effect"]
            if effects:
                yield "world", " ".join(
                    (e.get("subject", "") + " " + e["result"]).strip().rstrip(".") + "." for e in effects)
    if travel := changes.get("location"):
        destination = world.get("locations", {}).get(travel["after"], {}).get("name")
        if destination:
            yield "travel", f"Reached {destination}."


def record(db, game_id, revision, world, state, changes, outcomes, signals, action):
    entries = list(_amounts(changes, outcomes, action))
    if not entries and not changes and not signals and not any(o.get("discoveries") for o in outcomes):
        return
    view = IdentityView(world, state)
    for kind, text in _changes(world, state, changes, outcomes, signals):
        safe = view.text(text)
        entry = {"kind": kind, "text": safe[:1].upper() + safe[1:]}
        if entry not in entries:
            entries.append(entry)
    if entries:
        db.execute("INSERT INTO player_events(game_id,revision,entries) VALUES (?,?,?)",
                   (game_id, revision, json.dumps(entries, ensure_ascii=False)))


def page(db, game_id, before, limit=5):
    """Read only eventful turns, newest first. Never split a turn across pages."""
    rows = db.execute("""SELECT revision,entries FROM player_events
                         WHERE game_id=? AND revision<? ORDER BY revision DESC LIMIT ?""",
                      (game_id, before, limit + 1))
    groups, count = [], 0
    for revision, raw in rows:
        if count >= limit:
            return {"turns": groups, "more": True}
        entries = json.loads(raw)
        # Upgrade numeric-only entries on display without rewriting old saves
        # or replaying their encounters. New turns need no extra lookup.
        other = [e for e in entries if not re.fullmatch(r"[+-]\d+ (?:HP|silver)", e["text"])]
        if len(other) != len(entries):
            row = db.execute("""SELECT action,changes,outcomes FROM turn_changes
                                WHERE game_id=? AND revision=?""", (game_id, revision)).fetchone()
            if row:
                entries = [*_amounts(json.loads(row[1]), json.loads(row[2]), row[0]), *other]
        groups.append({"turn": revision, "entries": entries})
        count += len(entries)
    return {"turns": groups, "more": False}


def install(db, worlds):
    """Index public facts from older saves once. Never reconstruct past opinions."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_events'").fetchone():
        return
    db.execute("""CREATE TABLE player_events (
        game_id TEXT NOT NULL, revision INTEGER NOT NULL, entries TEXT NOT NULL,
        PRIMARY KEY(game_id,revision),
        FOREIGN KEY(game_id,revision) REFERENCES turn_changes(game_id,revision) ON DELETE CASCADE
    ) WITHOUT ROWID""")
    for game_id, raw in db.execute("SELECT id,state FROM games"):
        world = worlds.get(json.loads(raw).get("location"))
        if not world:
            continue
        # Use only names and objects already known at the time of each entry.
        state = {"npc_state": {}, "objects": {}}
        rows = db.execute("""SELECT revision,changes,outcomes,action FROM turn_changes
                             WHERE game_id=? ORDER BY revision""", (game_id,))
        for revision, delta, outcomes, action in rows:
            changes = json.loads(delta)
            for field in state:
                for key, change in changes.get(field, {}).items():
                    if change["after"]:
                        state[field][key] = change["after"]
            record(db, game_id, revision, world, state, changes, json.loads(outcomes), {}, action)
