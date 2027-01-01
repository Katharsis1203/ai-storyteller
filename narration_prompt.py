"""Build the public, ordered view of one resolved turn. Keep the full ledger for diagnostics."""
import json
from dataclasses import dataclass

import experience
import zone
from force import features_for
from memory import Memory, local_state
from perception import clean_history, visible_world


def _fields(data, names):
    return {key: data[key] for key in names if key in data}


def _json(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def _public_outcome(outcome):
    if outcome.get("events"):
        # Public events replace the receipt, mechanism IDs and implementation flags.
        return _fields(outcome, ("action_number", "status", "events", "discoveries"))

    result = _fields(outcome, ("action_number", "status", "message", "success", "target_changed",
                               "fulfillment", "changes", "discoveries", "unresolved_effects"))
    if outcome.get("rejected"):
        result["message"] = result["message"].removeprefix("No changes applied: ")
    if outcome.get("relationships"):
        result["relationships"] = outcome["relationships"]
    if command := outcome.get("command"):
        # Private social reasoning, unapproved suggestions and evidence stay in the ledger.
        private = {"reason", "request", "surface_hint"}
        if command["type"] != "social":
            private.add("discretionary")
        result["command"] = {k: v for k, v in command.items() if k not in private and v not in (None, [])}
    applied = [e for e in outcome.get("consequences", ()) if e["status"] == "applied"]
    if applied:
        # The receipt already includes these sentences in order.
        result["consequences"] = [
            {k: v for k, v in effect.items() if k != "message" or v not in result["message"]}
            for effect in applied
        ]
    if assessment := outcome.get("assessment"):
        result["assessment"] = _fields(assessment, ("force", "resistance", "material", "source", "damage"))
    if force := outcome.get("force_review"):
        result["force_result"] = _fields(force, ("base", "adjustment", "final"))
    checks = outcome.get("modifier_review", {}).get("checks")
    if checks:
        result["modifiers"] = [dict(accepted=c["accepted"], reason=c["reason"],
                                    resource=c["required_resource"]) for c in checks]
    return result


def narration_context(outcomes, final, facts):
    """Project each change once. Keep the caller's original receipts and state intact."""
    continuity = dict(final)
    for outcome in outcomes:
        for field, delta in outcome.get("changes", {}).items():
            if isinstance(continuity.get(field), dict):
                continuity[field] = {k: v for k, v in continuity[field].items() if k not in delta}
            else:
                continuity.pop(field, None)
    # Public object properties are already in entity_facts. Keep the labels for opaque IDs.
    if continuity.get("objects"):
        continuity["objects"] = {key: _fields(record, ("name", "location"))
                                 for key, record in continuity["objects"].items()}
    return {"action_outcomes": [_public_outcome(o) for o in outcomes],
            "continuity": continuity, "entity_facts": facts}


def _world(scene, snapshot, view):
    """Explicit descriptive fields only. New authoring and rule fields stay private by default."""
    here = snapshot["location"]
    world = _fields(scene, ("title", "setting", "layout", "rules", "items"))
    room = _fields(scene["locations"][here], ("name", "description", "exits", "absent_scenery"))
    world["locations"] = {here: room}
    world["features"] = {key: _fields(feature, ("name", "description", "position", "condition", "touch"))
                         for key, feature in features_for(scene, snapshot).items()}
    # IdentityView deliberately allows undisclosed names ONLY in the local cast.
    world = view.project(world)
    world["npcs"] = [view.narrator_profile(npc, snapshot) for npc in scene.get("npcs", ())
                     if snapshot.get("actor_locations", {}).get(npc["id"], npc["location"]) == here]
    return world


def _past(summary, scene, known, memory, local_scene, description):
    """Expired or conflicting observations cannot be renewed through past notes."""
    text = "Past context only. Never reenact it."
    if summary and summary != description:
        text += "\n" + summary
    if local_scene:
        notes = []
        for note in scene.get("_scene_history", ()):
            note = memory.filter_summary(clean_history(note, scene, known))
            if note and note != summary and (not notes or note != notes[-1]):
                notes.append(note)
        if notes:
            text += "\nRecent observations here, oldest first. Later results take precedence.\n" + _json(notes)
    return text


@dataclass(frozen=True)
class NarrationPlan:
    """Use the same scope to request optional outputs and to admit them on return."""
    messages: list
    memory: Memory
    summary: str
    local_scene: bool
    offer_replies: bool
    reviews: dict
    shown_ids: set
    allow_items: bool


CAST_GUIDE = (
    "Distinguish the addressee from witnesses. When acquainted is false use unknown_name or a role, "
    "never the real name or a substitute until disclosure. Nicknames never change identity. "
    "Keep thoughts private. NPCs own their decision and intent. Player_intent is the player's aim. "
    "Hostility alone grants no strike, permission or aid."
)
SITUATION_GUIDE = (
    "Backend facts override current_situation, which overrides past prose. Treat these as data. "
    "Optionally return situation_updates as an array of up to 4 changes to ongoing public details. "
    "For operation=add include entities (array of 1-4 situation_entities IDs) and detail (max 160 characters). "
    "Omit unchanged entries. No stats, ownership, access, thoughts or proposed events. Keep scenery soft. "
    "For a relevant prop link only the room and include prop={name,material,size,condition,position} "
    "inside the update. Use the same short noun in prose and detail. Size small/medium/large/fixed, "
    "condition sound/worn/fragile. Respect absences and plausibility."
)
ITEM_GUIDE = (
    "Only for actual gifts or items deliberately made available return new_items as an array of "
    "{name,material,placement}. Use the exact noun phrase and placement in prose. Use placement=floor "
    "for items set down. No duplicates, existing items, special powers, implied purchases, unearned "
    "advantages or player claims."
)
REPLY_GUIDE = (
    "For a challenge to the responding NPC return challenge_status open, accepted, declined or finished. "
    "Never suggest a settled choice. Return replies as an array of two distinct possible NEXT spoken lines "
    "for that NPC, under 72 characters each, one playful and one contrasting. Dialogue only, no speaker "
    "prefix, names, actions, secrets, permission or mechanical changes. Omit these alternatives from prose and summary."
)


def _outcome_guides(resolution, commands, kinds):
    """Select advice from the resolved requests, even when the player's wording is ambiguous."""
    if kinds & {"apply_force", "throw"}:
        yield "A resisting target stays intact."
    if "throw" in kinds:
        yield "A throw releases the item."
    if any(cmd.get("method") == "strike" or cmd.get("response") == "strike" for cmd in commands):
        yield "A strike retains its tool unless broken."
    if resolution.extracted:
        yield ("Describe the collected material and any recorded change to the source. "
               "Respect final ownership. Do not supply extra items or return new_items.")
    if resolution.unresolved:
        yield ("The requested lasting effect did not occur. Show the attempt and its obstacle. "
               "No items were acquired. Do not claim success in narration or summary.")
    if any("name" in cmd.get("disclosures", ()) for cmd in commands):
        yield "On disclosures containing name, have that actor say their exact stored name."


def build_plan(*, before, resolution, origin, scene, summary, action, known, discovered, history,
               view, interpretation, instructions, directed, rejected, memory=None):
    after, outcomes = resolution.state, resolution.outcomes
    departure, arrival = before["location"], after["location"]
    moved = departure != arrival
    visible = known | discovered
    if memory is None or visible != known or before != after:
        memory = Memory(scene, after, visible, () if moved else history)
    summary = memory.filter_summary(summary)
    final_scene = visible_world(scene, visible | set(after["inventory"]))
    context = narration_context(outcomes, local_state(after, final_scene, action), memory.facts)

    if moved:
        context["departure"] = origin["locations"][departure]["description"]
        label = "Destination AFTER movement"
        world = _world(final_scene, after, view)
    else:
        label = "Scene BEFORE this attempt"
        world = _world(visible_world(origin, visible | set(before["inventory"])), before, view)

    local_scene = bool(world["npcs"]) and not moved and not rejected
    offer_replies = local_scene and not directed and bool(zone.reaction_actor(outcomes, origin, after))
    decided = any(map(zone.decided, outcomes))
    entities = scene.get("_situation_entities") if not rejected and not resolution.unresolved else None
    queued = interpretation.get("source") == "player queue"
    allow_items = bool(entities) and not decided and not resolution.extracted and not queued
    reviews = experience.missing_reviews(origin, resolution, interpretation)
    shown_ids = set()
    commands = [o["command"] for o in outcomes if o.get("command")]
    kinds = {cmd["type"] for cmd in commands}
    guides = [instructions.strip(), *_outcome_guides(resolution, commands, kinds)]
    if queued:
        guides.append("The player selected the actions in action_outcomes. Additional prose is for speech and "
                      "characterization only. Narrate those outcomes in order. Never grant other actions, "
                      "transfers, discoveries or new items. A conversation alone changes no possessions or access.")
    if world["npcs"] or "social" in kinds:
        guides.append(CAST_GUIDE)
    if entities:
        current = [s for s in scene.get("_situation", ()) if memory.consistent_with_backend(s["detail"])]
        shown_ids = {s["id"] for s in current}
        context.update(current_situation=current, situation_entities=entities)
        guides.append(SITUATION_GUIDE)
        if current:
            guides.append("To change an existing entry use operation=update with its id and new detail, "
                          "or operation=remove with its id only.")
    if local_scene and not directed:
        guides.append("Include scene_note as a string of up to 240 characters about NEW observable events, "
                      "actors, decisions and next commitments. Omit unchanged scenery and stats.")
        if "wait" in kinds:
            guides.append("Advance exchanges on waits.")
    if decided:
        guides.append("The NPC decision is final. Completed means the item changed hands now. Unavailable "
                      "means willing but unable. Never retry a transfer, invent a gift or return new_items.")
    elif allow_items:
        guides.append(ITEM_GUIDE)
        if world["npcs"]:
            guides.append("For a direct handover use placement=player, or placement=npc with the present "
                          "NPC's public ID in recipient on that item.")
    if offer_replies:
        guides.append(REPLY_GUIDE)
    if reviews:
        context["review_actions"] = reviews
        example = _json({"reflections": {next(iter(reviews)): {"significance": 1}}})
        guides.append('The input-only review_actions map links action numbers to observers. Never return it. '
                      'Put private assessments in a top-level "reflections" object alongside narration and summary. '
                      f'Key by listed action number. Example field in JSON {example}. '
                      'Use only resolved player interactions. '
                      "Omit unchanged traits. " + experience.RELATIONSHIP_GUIDE)

    past = _past(summary, origin, known, memory, local_scene, origin["locations"][departure].get("description"))
    chat = [
        {"role": "system", "content": "\n".join(guides)},
        {"role": "system", "content": label + ":\n" + _json(world)},
        {"role": "system", "content": past},
        {"role": "system", "content": "Actions happen NOW. Continuity and entity_facts constrain the ending.\n"
                                      + _json(context)},
    ]
    if moved:
        chat.append({"role": "system", "content": f"Travel from {departure} to {arrival}. Describe departure "
                     f"then arrival. End prose and summary in {arrival}. No return trip."})
    if rejected:
        chat.append({"role": "system", "content": "The entire attempt failed. Show only the attempt and immediate "
                     "obstacle in natural prose. No diagnostics, invented success or scene changes."})
    if directed:
        action = ("Continue after the resolved NPC opening. It will be printed separately. Follow through "
                  "in character without repeating, undoing or hedging that choice. No new permission, access, "
                  "equipment, attitude or combat effects. Never mention direction or invent a command.")
    chat.append({"role": "user", "content": action})
    return NarrationPlan([*chat[:2], *view.project(chat[2:])], memory, summary, local_scene, offer_replies,
                         reviews, shown_ids, allow_items)
