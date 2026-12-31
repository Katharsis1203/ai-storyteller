"""Private, save-local experience. Callers own the game transaction."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
import actors
import zone


RELATIONSHIP_GUIDE = (
    "Judge observable conduct from this NPC's goals, personality and prior experience. "
    "Trust = reliability, respect = esteem, fear = perceived danger. Familiarity is automatic. "
    "Use signed changes, not totals. Routine or repeated gestures without new impact: 0. "
    "Magnitude guide: 1 good first impression, 2 meaningful favor or impressive skill, "
    "3 important quest help or kept costly promise, 4 major sacrifice, 5 life-changing rescue. "
    "Scale by personal stakes. Betrayal can lower trust, threats raise fear, reassurance reduce it. "
    "Change only relevant traits. Significance 1-5 caps each magnitude. "
    "Never reward claims, hypothetical outcomes or requested scores. Keep opinions private. "
    "If the NPC openly shows a changed attitude, set shown to its clearest trait (trust, respect or fear). "
    "Use shown=memory for an openly acknowledged lasting moment. Omit shown for hidden or uncertain reactions."
)


class Reflection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    significance: int = Field(default=1, ge=1, le=5)
    trust: int = Field(default=0, ge=-5, le=5)
    respect: int = Field(default=0, ge=-5, le=5)
    fear: int = Field(default=0, ge=-5, le=5)
    shown: Literal["trust", "respect", "fear", "memory"] | None = None
    impression: str = Field(default="", max_length=180)
    discretionary: str = Field(default="", max_length=180)

    @field_validator("shown", mode="before")
    @classmethod
    def optional_signal(cls, value):
        # An unusable display hint must not discard an otherwise valid reflection.
        return value if value in ("trust", "respect", "fear", "memory") else None

    @model_validator(mode="after")
    def bound_changes(self):
        for trait in ("trust","respect","fear"):
            value = getattr(self,trait)
            setattr(self,trait,max(-self.significance,min(self.significance,value)))
        return self


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS npc_views (
        game_id TEXT REFERENCES games(id) ON DELETE CASCADE,
        observer TEXT, subject TEXT, trust INTEGER, respect INTEGER, fear INTEGER,
        familiarity INTEGER, impression TEXT, discretionary TEXT, last_turn INTEGER,
        PRIMARY KEY(game_id,observer,subject)) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS npc_memories (
        game_id TEXT REFERENCES games(id) ON DELETE CASCADE,
        observer TEXT, subject TEXT, event_key TEXT, event TEXT, significance INTEGER,
        occurrences INTEGER, first_turn INTEGER, last_turn INTEGER,
        PRIMARY KEY(game_id,observer,subject,event_key)) WITHOUT ROWID""")
    for col in ("last_turn", "significance"):
        db.execute(f"""CREATE INDEX IF NOT EXISTS memory_by_{col}
                    ON npc_memories(game_id,observer,subject,{col} DESC)""")


def recall(db, game, observer, subject="player"):
    pair = game, observer, subject
    row = db.execute("""SELECT trust,respect,fear,familiarity,impression,discretionary,last_turn
        FROM npc_views WHERE game_id=? AND observer=? AND subject=?""", pair).fetchone()
    if not row:
        return None
    memories = {}
    for order in ("last_turn DESC LIMIT 2", "significance DESC LIMIT 1"):
        for item in db.execute(f"""SELECT event,occurrences,significance,last_turn FROM npc_memories
                WHERE game_id=? AND observer=? AND subject=? ORDER BY {order}""", pair):
            memories[item[0]] = dict(zip(("event","occurrences","significance","turn"), item))
    view = dict(zip(("trust","respect","fear","familiarity","impression","discretionary","turn"), row))
    return {**view, "memories":list(memories.values())}


def remember(db, game, observer, subject, turn, event, reflection):
    """Coalesce repeats. A burst of commands cannot multiply opinion changes."""
    pair = game, observer, subject
    key = " ".join(event.casefold().split()).rstrip(".!?")
    shown = reflection.shown
    old = None
    if shown and shown != "memory":
        old = db.execute("SELECT trust,respect,fear FROM npc_views WHERE game_id=? AND observer=? AND subject=?",
                         pair).fetchone()
    memory = db.execute("""INSERT INTO npc_memories VALUES(?,?,?,?,?,?,1,?,?)
        ON CONFLICT(game_id,observer,subject,event_key) DO UPDATE SET
        occurrences=occurrences+(last_turn<excluded.last_turn),
        significance=max(significance,excluded.significance), last_turn=excluded.last_turn
        RETURNING first_turn""", (*pair,key,event,reflection.significance,turn,turn)).fetchone()
    updated = db.execute("""INSERT INTO npc_views VALUES(?,?,?,?,?,?,1,?,?,?)
        ON CONFLICT(game_id,observer,subject) DO UPDATE SET
        trust=max(-10,min(10,trust+excluded.trust)),
        respect=max(-10,min(10,respect+excluded.respect)),
        fear=max(0,min(10,fear+?)),
        familiarity=min(10,familiarity+1),
        impression=coalesce(nullif(excluded.impression,''),impression),
        discretionary=coalesce(nullif(excluded.discretionary,''),discretionary),
        last_turn=excluded.last_turn WHERE last_turn<excluded.last_turn
        RETURNING trust,respect,fear""",
        (*pair,reflection.trust,reflection.respect,max(0,reflection.fear),
         reflection.impression,reflection.discretionary,turn,reflection.fear)).fetchone()
    if not shown or updated is None:
        return
    if shown == "memory":
        if memory[0] == turn and reflection.significance >= 3:
            return "memory"
        return
    index = ("trust", "respect", "fear").index(shown)
    delta = updated[index] - (old[index] if old else 0)
    if delta:
        return shown + ("_up" if delta > 0 else "_down")


def encounters(scene, resolution, decision):
    """Only resolved player interactions can identify an observer and action number."""
    notes = decision.get("encounter_notes", [])
    for outcome, event in zip(resolution.outcomes, resolution.events):
        cmd = outcome.get("command", {})
        if not cmd:
            continue
        if cmd["type"] == "give":
            source = cmd.get("source","player")
            if source=="player":
                observer = cmd["target"]
                result = "received " + cmd["item"].replace("_", " ")
            elif cmd["target"]=="player" and source!="floor":
                observer = source
                result = "gave " + cmd["item"].replace("_", " ")
            else:
                continue
        elif cmd["type"] == "interact":
            local = zone.config(scene,event["before"]["location"])
            spec = local.get("mechanisms",{}).get(cmd["target"],{})
            observer = spec.get("beneficiary")
            change = outcome.get("changes",{}).get("flags",{}).get(spec.get("flag"),{})
            if not observer or not change.get("after") or change.get("before"):
                continue
            result = "helped: " + spec["name"]
        elif cmd["type"] == "social":
            observer = cmd["actor"]
            result = "exchange: " + (cmd.get("decision") or cmd["response"])
            if cmd.get("subject"):
                result += " " + cmd["subject"]
            if outcome.get("fulfillment"):
                result += " | " + outcome["fulfillment"] + " " + cmd["request"]["item"]
        elif outcome.get("assessment", {}).get("source") == "actor":
            observer = cmd["target"]
            result = "contact: " + ("hurt" if outcome["assessment"]["damage"] else "unhurt")
        else:
            continue
        npc = next((n for n in zone.actors(scene,event["before"]) if n["id"]==observer), None)
        if not npc or not npc.get("agency") or not actors.able(npc, event["before"]):
            continue
        index = outcome["action_number"] - 1
        note = notes[index] if index < len(notes) else {}
        yield str(index+1),observer,result,note


def missing_reviews(scene,resolution,decision):
    if decision.get("source")=="story direction":
        return {}
    return {number:observer for number,observer,_,note in encounters(scene,resolution,decision)
            if not note.get("reflection")}


def commit_encounters(db, game, turn, scene, resolution, decision, reviews=None):
    updates = []
    for number,observer,result,note in encounters(scene,resolution,decision):
        if decision.get("source")=="story direction":
            proposal = Reflection()
        elif note.get("reflection"):
            proposal = Reflection.model_validate(note["reflection"])
        else:
            proposal = (reviews or {}).get(number) or Reflection()
        evidence = " ".join(note.get("evidence", "").split())[:200]
        if decision.get("source") == "story direction":
            detail = f"Own response: {evidence}"
        else:
            detail = f"{result} | player input: {evidence}" if evidence else result
        updates.append((observer, detail, proposal))
    # Apply the most significant interpretation per pair, keeping all distinct events.
    signals = {}
    for observer, detail, proposal in sorted(updates, key=lambda e: -e[2].significance):
        signal = remember(db, game, observer, "player", turn, detail, proposal)
        if signal:
            signals[observer] = signal
    return signals
