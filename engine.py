"""Narration adapter. All hard state transitions live in rules.py."""
import re
# Compatibility for callers patching engine.httpx.post and engine.time.sleep.
import time
import httpx
import zone
import situation
import experience
from objects import NewItem, claims_acquisition
from demo_narration import demo_narration
from identity import IdentityView, acquainted, name_conflict
from perception import clean_history
from narration_prompt import build_plan, narration_context
from pydantic import BaseModel, ConfigDict, Field
from model_input import ModelError, InvalidModelOutput
from provider import call_model, playtest_delay
from settings import ROOT, WORLD, INN, WORLDS, PROMPT, NARRATOR_PROMPT, mode
from pydantic import ValidationError, ValidationInfo, field_validator, model_validator
from rules import (GameState, RULES_VERSION, CATALOG, INJURIES, RECOVERY,
                   describe_changes, resolve_action, upgrade_state)


# A narrator may echo the summary checklist as separate metadata. These fields
# have no mechanical meaning and must never be copied into memory or game state.
SUMMARY_METADATA = frozenset({"timing", "participants", "active_agreements", "appearance_changes", "next_move"})


class NarratedTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    narration: str = Field(min_length=1, max_length=8000)
    summary: str = Field(min_length=1, max_length=1800)
    replies: list[str] = Field(default_factory=list)

    new_items: list[NewItem] = Field(default_factory=list)
    reflections: dict[str,experience.Reflection] = Field(default_factory=dict)

    @field_validator("reflections", mode="before")
    @classmethod
    def optional_reflections(cls, value):
        reviews = {}
        if isinstance(value,dict):
            for key in ("1","2","3","4","5","6"):
                if key not in value:
                    continue
                try:
                    reviews[key] = experience.Reflection.model_validate(value[key])
                except ValidationError:
                    continue
        return reviews

    @model_validator(mode="before")
    @classmethod
    def normalize_narrative_fields(cls, value, info: ValidationInfo):
        """Recover misplaced narrative fields before their normal validators run."""
        if not isinstance(value, dict):
            return value
        if (info.context or {}).get("model_response"):
            value = {k: v for k, v in value.items() if k not in SUMMARY_METADATA}
            if "review_actions" in value:
                # Some narrators reuse the input map's name. Never merge two assessments.
                misplaced = value.pop("review_actions")
                value.setdefault("reflections", misplaced)
        if not isinstance(value.get("summary"), dict):
            return value
        nested = value["summary"]
        for key in ("summary","text","scene_note"):
            text = nested.get(key)
            if isinstance(text,str) and 0 < len(text.strip()) <= 1800:
                result = {**value,"summary":text.strip()}
                for field in ("scene_note","situation_updates","challenge_status","replies"):
                    if field in nested:
                        result.setdefault(field,nested[field])
                return result
        return value

    @field_validator("new_items", mode="before")
    @classmethod
    def item_proposals(cls, value):
        items = []
        for raw in value[:3] if isinstance(value,list) else ():
            try:
                items.append(NewItem.model_validate(raw))
            except ValidationError:
                continue
        return items

    situation_updates: list[situation.Update] = Field(default_factory=list)

    @field_validator("situation_updates", mode="before")
    @classmethod
    def optional_updates(cls, value):
        return situation.proposals(value)

    scene_note: str | None = None
    challenge_status: str | None = None

    @field_validator("scene_note", mode="before")
    @classmethod
    def short_note(cls, value):
        if isinstance(value, str) and 0 < len(value.strip()) <= 240:
            return value.strip()
        return None

    @field_validator("challenge_status", mode="before")
    @classmethod
    def known_status(cls, value):
        return value if value in ("open","accepted","declined","finished") else None

    @field_validator("replies", mode="before")
    @classmethod
    def optional_replies(cls, value):
        return zone.dialogue_options(value)


def is_inspection(action):
    """Explicit OOC markers and unmistakable HUD/debug questions are read-only."""
    text = action.lower().strip()
    if any(marker in text for marker in ("(to ai)", "(ooc)", "[ooc]")):
        return True
    if re.match(r"^(ooc|debug|to ai)\s*:", text):
        return True
    question = re.match(r"^(why|how|yo\s+why)\b", text)
    return bool(question and re.search(r"\b(hp|hud|health\s+bar|hp\s+bar|hurtin(?:g)?|health\s+stat)\b", text))


def explain_saved_state(game):
    state = game["state"]
    lines = [f"Saved health: {state['health']} / {state['max_health']}. Silver: {state['silver']}."]
    for record in reversed(game["change_log"]):
        if "health" in record["changes"]:
            change = record["changes"]["health"]
            delta = change["after"] - change["before"]
            lines.append(f"Last saved health change: {change['before']} -> {change['after']} ({delta:+d}) on turn {record['revision']}.")
            break
    else:
        lines.append("No health change has been recorded in this save.")
    lines.append("This stats question did not advance the story or change the save. The HUD uses saved values, not claims in the narration. Export a debug report for the exact model inputs, outputs, and resolved changes captured since the logging update.")
    return "\n\n".join(lines)


def _continuity_issue(text, outcomes):
    """Check one public text field against the same resolved facts."""
    if len(outcomes)==1 and zone.decided(outcomes[0]):
        outcome = outcomes[0]
        decision = outcome["command"]["decision"]
        contradiction = {
            "accepted": r"\b(?:refuses?|refused|declines?|declined|rejects?|rejected|won't help)\b",
            "refused": r"\b(?:agrees?|agreed|accepts?|accepted|hands you|gives you)\b",
            "counteroffer": r"\b(?:accepts outright|agrees unconditionally)\b",
        }[decision]
        if outcome.get("fulfillment")=="unavailable":
            contradiction += r"|\b(?:hands you|gives you|passes it to you)\b"
        elif outcome.get("fulfillment")=="completed":
            contradiction += r"|\b(?:nothing changes hands|no items change hands|nothing to give)\b"
        if re.search(contradiction,text,re.I):
            return "Restored the resolved NPC choice."
    contacts = [o for o in outcomes if "target_changed" in o]
    if not contacts or any(o["target_changed"] for o in contacts):
        return None
    if any(o.get("changes", {}).get("objects") for o in outcomes):
        return None  # A tool or projectile may genuinely have broken.
    broken = r"\b(?:snaps?|snapped|breaks?|broke|broken|shatters?|shattered|splinters?|splintered|detached|dislodged|gives? way|gave way|comes? free|came free|fragment|fragments)\b"
    for match in re.finditer(broken, text, re.I):
        if not re.search(r"\b(?:no|not|never|cannot|without|\w+n['’]t)\s+$", text[:match.start()], re.I):
            return "Possible invented breakage after resisted force."
    return None


def _restore(reply, outcomes, summary, trace, reason, *, keep_prose=False):
    """Discard side proposals from a contradictory response. Retain earlier continuity."""
    trace["continuity_fallback"] = reason
    facts = " ".join(o["message"] for o in outcomes)
    return NarratedTurn(narration=reply.narration if keep_prose else facts[:8000],
                        summary=(summary + "\n" + facts)[-1800:])


def check_continuity(reply, outcomes, summary, trace):
    """A bad summary or note need not replace accurate, original prose."""
    if reason := _continuity_issue(reply.narration, outcomes):
        return _restore(reply, outcomes, summary, trace, reason)
    if reason := _continuity_issue(reply.summary, outcomes):
        return _restore(reply, outcomes, summary, trace, reason, keep_prose=True)
    if reply.scene_note and (reason := _continuity_issue(reply.scene_note, outcomes)):
        trace["continuity_fallback"] = reason
        return reply.model_copy(update={"scene_note": None})
    return reply


def reversed_route(text, origin, destination):
    """Catch explicit reverse travel, including a reversed continuity summary."""
    text = re.sub(r"[-\u2010\u2011_]", " ", text.casefold())
    def place(key):
        return r"(?:the )?" + re.escape(key.replace("_", " ").casefold()) + r"\b"
    old, new = place(origin), place(destination)
    return bool(re.search(
        rf"\b(?:from {new} (?:back )?to {old}|(?:you|player) (?:leave|leaves|exit|exits) {new}"
        rf"|(?:you|player) (?:re ?enter|enter|return to|step into|walk into|go back to)s? {old}"
        rf"|(?:you|player) (?:are|is) (?:back|now) in {old}|you re ?enter the [^.!?]{{0,40}}you came from)", text))


def _finish(reply, plan, resolution, *, action, opening, departure, cast, view, trace):
    outcomes = resolution.outcomes
    arrival = resolution.state["location"]
    if departure != arrival:
        reverse = reversed_route(reply.narration, departure, arrival)
        if reverse or reversed_route(reply.summary, departure, arrival):
            reply = _restore(reply, outcomes, plan.summary, trace, "Reversed travel. Restored the resolved route.",
                             keep_prose=not reverse)
    reply = check_continuity(reply, outcomes, plan.summary, trace)
    speakers = {n["id"]: n for n in cast.get("npcs", ())}
    if len(outcomes) == 1 and not opening:
        cmd = outcomes[0].get("command", {})
        if cmd.get("type") == "social":
            actor = speakers[cmd["actor"]]
            disclosed = acquainted(actor, resolution.state)
            conflict = name_conflict(reply.narration, action, actor, disclosed)
            if conflict or name_conflict(reply.summary, action, actor, disclosed):
                reply = _restore(reply, outcomes, plan.summary, trace, "The speaker supplied an unapproved identity.",
                                 keep_prose=not conflict)

    prose, summary = reply.narration, reply.summary
    if opening:
        if not prose.startswith(opening):
            prose = opening + " " + prose
        if opening not in summary:
            summary = (summary + " " + opening)[-1800:]
    for outcome in outcomes:
        cmd = outcome.get("command", {})
        if cmd.get("type") == "social" and "name" in cmd.get("disclosures", ()):
            name = speakers[cmd["actor"]]["name"]
            if name.casefold() not in prose.casefold():
                prose = f'"My name is {name}." ' + prose

    return NarratedTurn(
        narration=view.text(prose)[:8000],
        summary=view.text(summary)[:1800],
        reflections={k: v for k, v in reply.reflections.items() if k in plan.reviews},
        new_items=reply.new_items if plan.allow_items else [],
        situation_updates=[u for u in reply.situation_updates
                           if (u.id is None or u.id in plan.shown_ids)
                           and (not u.detail or plan.memory.consistent_with_backend(u.detail))],
        scene_note=view.text(reply.scene_note) if plan.local_scene and reply.scene_note and not opening else None,
        challenge_status=(reply.challenge_status or zone.challenge_status(summary)) if plan.offer_replies else None,
        replies=view.project(reply.replies) if plan.offer_replies else [],
    )


def generate_turn(state, summary, action, trace=None, resolution=None, known=None, history=(), scene=None,
                  starting_scene=None, *, memory=None, view=None):
    """Route one provisional result to direct, demo or live narration. Saving belongs to the caller."""
    if trace is None:
        trace = {}
    scene = scene or WORLDS[state["location"]]
    starting_scene = starting_scene or scene
    if resolution is None:
        resolution = resolve_action(state, action, scene)
    trace.update(rules_version=RULES_VERSION, action_outcomes=resolution.outcomes, state_events=resolution.events,
                 resolved_state=resolution.state, resolved_changes=describe_changes(state, resolution.state))
    # Include off-screen actors when filtering old summaries and cross-room references.
    if view is None:
        view = IdentityView(WORLDS.get(state["location"], starting_scene), resolution.state)
    backend = mode()
    blocked = [o for o in resolution.outcomes if o["status"] == "blocked"]
    rejected = any(o.get("rejected") for o in blocked)
    if blocked and (not rejected or backend != "groq"):
        obstacle = " ".join(o["message"].removeprefix("No changes applied: ") for o in blocked)
        return NarratedTurn(narration=view.text(obstacle)[:8000],
                            summary=view.text(summary or scene.get("opening") or obstacle)[:1800])

    interpretation = trace.get("interpretation", {})
    source = interpretation.get("source")
    opening = resolution.outcomes[0]["message"] if source == "story direction" and resolution.events else None
    known = set(known or ())
    discovered = {key for o in resolution.outcomes for key in o.get("discoveries", ())}
    summary = clean_history(summary, starting_scene, known)
    if backend == "demo" or source == "scenario shortcut":
        prose = demo_narration(scene, resolution, state["location"], opening or action, discovered)
        return NarratedTurn(narration=view.text(prose), summary=view.text(
            "\n".join((summary, opening or action, prose)))[-1800:])
    if backend != "groq":
        raise ModelError("Set STORYTELLER_MODE to demo or groq in .env.")

    plan = build_plan(
        before=state, resolution=resolution, origin=starting_scene, scene=scene, summary=summary,
        action=action, known=known, discovered=discovered, history=history, view=view,
        interpretation=interpretation, instructions=PROMPT + "\n" + NARRATOR_PROMPT,
        directed=bool(opening), rejected=rejected, memory=memory,
    )
    reply = call_model("narrate", plan.messages, NarratedTurn, trace)
    if rejected or resolution.unresolved:
        # Keep natural obstacle prose, but no side proposals or invented continuity.
        prose = reply.narration if "no changes applied:" not in reply.narration.casefold() else "You try, but get no further."
        if claims_acquisition(prose):
            trace["continuity_fallback"] = "Discarded an unconfirmed inventory gain."
            prose = "You try, but come away with nothing new to carry."
        return NarratedTurn(narration=view.text(prose)[:8000],
                            summary=view.text(plan.summary or starting_scene["opening"])[:1800])
    return _finish(reply, plan, resolution, action=action, opening=opening, departure=state["location"],
                   cast=starting_scene, view=view, trace=trace)
