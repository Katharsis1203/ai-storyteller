"""Narration adapter. All hard state transitions live in rules.py."""
import json
import os
import re
import time
from pathlib import Path
import httpx
from force import features_for
from identity import IdentityView
from memory import Memory, local_state
from perception import visible_world, clean_history
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field
from diagnostics import redact
from rules import GameState, RULES_VERSION, CATALOG, INJURIES, RECOVERY, describe_changes, resolve_action, upgrade_state

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
WORLD = json.loads((ROOT / "world.json").read_text(encoding="utf-8"))
WORLD["initial_state"]=upgrade_state(WORLD["initial_state"])
INN = json.loads((ROOT / "inn.json").read_text(encoding="utf-8"))
INN["items"].setdefault("healing_leaf", "Healing leaf")
INN["initial_state"] = upgrade_state(INN["initial_state"])
WORLDS = {"inn": INN, **dict.fromkeys(WORLD["locations"], WORLD)}
PROMPT = (ROOT / "prompt.txt").read_text(encoding="utf-8")
NARRATOR_PROMPT = (ROOT / "narrator_prompt.txt").read_text(encoding="utf-8")

class NarratedTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    narration: str = Field(min_length=1, max_length=8000)
    summary: str = Field(min_length=1, max_length=1800)

class ModelError(Exception):
    pass

def mode():
    return os.getenv("STORYTELLER_MODE", "demo").strip().lower()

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


def call_model(stage, messages, schema, trace):
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        raise ModelError("Add GROQ_API_KEY to your local .env file, then restart the server.")
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    payload = {"model": model, "messages": messages, "response_format": {"type": "json_object"}, "temperature": 0 if stage in {"plan", "interpret", "relevance"} else 0.7, "max_completion_tokens": 3000}
    if model.startswith("openai/gpt-oss-"):
        payload["reasoning_effort"] = "low"
    entry = {"stage": stage, "request": redact(payload)}
    trace.setdefault("calls", []).append(entry)
    started = time.monotonic()
    try:
        response = httpx.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=60)
        entry["http_status"] = response.status_code
        entry["provider_request_id"] = response.headers.get("x-request-id")
        if response.is_error:
            entry["response_error"] = redact(response.text)
        response.raise_for_status()
        body = response.json()
        # Preserve actual content and usage, excluding private reasoning and headers.
        entry["response"] = redact({
            "id": body.get("id"), "model": body.get("model"), "usage": body.get("usage"),
            "choices": [{"finish_reason": c.get("finish_reason"), "content": c.get("message", {}).get("content")} for c in body.get("choices", [])],
        })
        choice = body["choices"][0]
        if choice.get("finish_reason") != "stop":
            raise ModelError(f"The {stage} reply did not finish. Your save is unchanged; export the debug report or try again.")
        parsed = schema.model_validate_json(
            choice["message"]["content"], strict=True, context={"model_response": True}
        )
        entry["parsed"] = redact(parsed.model_dump())
        return parsed
    except httpx.HTTPStatusError as exc:
        entry["error"] = {"type": type(exc).__name__, "status": exc.response.status_code}
        raise ModelError(f"Groq returned HTTP {exc.response.status_code} during {stage}. Check your key, model and quota. Your save is unchanged.") from exc
    except httpx.RequestError as exc:
        entry["error"] = {"type": type(exc).__name__, "message": redact(str(exc))}
        raise ModelError(f"Could not reach Groq during {stage}. Your save is unchanged; try again.") from exc
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        entry["error"] = {"type": type(exc).__name__, "message": redact(str(exc))}
        raise ModelError(f"The model returned invalid {stage} JSON. Your save is unchanged; export the debug report for details.") from exc
    finally:
        entry["duration_ms"] = round((time.monotonic() - started) * 1000)


def check_continuity(reply, outcomes, summary, trace):
    """Reject clear invented breakage in prose and memory after resisted contact."""
    contacts = [o for o in outcomes if "target_changed" in o]
    if not contacts or any(o["target_changed"] for o in contacts):
        return reply
    if any(o.get("changes", {}).get("objects") for o in outcomes):
        return reply  # A tool or projectile may genuinely have broken.
    text = reply.narration + "\n" + reply.summary
    broken = r"\b(?:snaps?|snapped|breaks?|broke|broken|shatters?|shattered|splinters?|splintered|detached|dislodged|gives? way|gave way|comes? free|came free|fragment|fragments)\b"
    if not re.search(broken, text, re.I):
        return reply
    trace["continuity_fallback"] = "Possible invented breakage after resisted force."
    resolved = " ".join(o["message"] for o in outcomes)
    return NarratedTurn(narration=resolved[:8000], summary=(summary + "\n" + resolved)[-1800:])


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


def generate_turn(state, summary, action, trace=None, resolution=None, known=None, history=(), scene=None, starting_scene=None):
    if trace is None:
        trace = {}
    scene = scene or WORLDS[state["location"]]
    if resolution is None:
        resolution = resolve_action(state, action, scene)
    known=set(known or ())
    starting_scene = starting_scene or scene
    discovered={k for o in resolution.outcomes for k in o.get('discoveries',[])}
    trace.update(rules_version=RULES_VERSION, action_outcomes=resolution.outcomes, state_events=resolution.events, resolved_state=resolution.state, resolved_changes=describe_changes(state, resolution.state))
    # Include off-screen actors when filtering old summaries and cross-room references.
    cast = WORLDS.get(state["location"], starting_scene)
    view = IdentityView(cast, resolution.state)
    blocked = [o for o in resolution.outcomes if o["status"] == "blocked"]
    # Authored obstacles already have in-world prose. Resolver errors need translation.
    rejected = any(o.get("rejected") for o in blocked)
    if blocked and (not rejected or mode() != "groq"):
        obstacle = " ".join(o["message"].removeprefix("No changes applied: ") for o in blocked)
        return NarratedTurn(narration=view.text(obstacle)[:8000], summary=view.text(summary or scene.get("opening") or obstacle)[:1800])
    summary=clean_history(summary, starting_scene, known)
    if mode() == "demo" or trace.get("interpretation", {}).get("source") == "scenario shortcut":
        features = features_for(scene, resolution.state)
        applied = [o["message"] for o in resolution.outcomes if o["status"] not in ("flavor_only","narrative_only")]
        here = resolution.state["location"]
        if here != state["location"]:
            narration = " ".join(applied)
        elif here == "cell":
            descriptions = {
                "wait": "Another drop strikes the floor. The silence stretches out again.",
                "observe": scene["locations"]["cell"]["description"] if any(resolution.state["flags"].get(d["when"]) for d in scene.get("_zone",{}).get("rooms",{}).get(here,{}).get("descriptions",[])) else "No light reaches you. The air smells of mildew. Water ticks against the bare stone.",
            }
            narration = " ".join(descriptions.get(o.get("command", {}).get("type"), o["message"])
                                 for o in resolution.outcomes if o["status"] not in ("flavor_only","narrative_only"))
            sensory = {
                "i listen in the dark": "Between the sounds of your own breathing, you hear water dripping into a shallow pool in one corner.",
                "i feel along the wall": "Your fingertips follow a shallow seam between two blocks of stone. Cold water runs down your wrist.",
                "i feel along the back left corner near the floor": features.get("loose_brick",{}).get("touch", "Your fingers meet the wall."),
                "i feel along the door": features.get("rusted_bar",{}).get("touch", "Your fingers meet the door."),
                "i follow the sound of dripping water": scene["features"]["floor_channel"]["touch"],
                "i feel under the door": scene["features"]["threshold"]["touch"],
            }
            detail = " ".join(features[k]["touch"] for k in sorted(discovered)) if not resolution.events else ""
            if not resolution.events:
                narration = sensory.get(action.lower().strip().rstrip(".!?"), detail or narration)
            narration = narration or "The cell is cold and utterly dark."
        elif here!="inn":
            narration = " ".join(msg for msg in applied if msg!="No tracked state changes.") or scene["locations"][here]["description"]
            dropped = [scene["items"].get(k,k.replace("_"," ")) for k,loc in resolution.state.get("floor_locations",{}).items() if loc==here]
            if dropped and not resolution.events:
                narration += " On the floor you see " + ", ".join(dropped) + "."
        else:
            narration = " ".join(applied) or "The messenger waits by the hearth while Senna and Elara watch the room."
        for outcome in resolution.outcomes:
            command = outcome.get("command",{})
            if command.get("type")=="social" and outcome["status"]=="applied":
                actor=next((n for n in scene["npcs"] if n["id"]==command["actor"]),None)
                if actor:
                    demo = actor.get("agency",{}).get("demo",{})
                    key = "neutral" if command["response"]=="speak" else command["response"]
                    if key in demo:
                        narration += " "+demo[key]
        return NarratedTurn(narration=view.text(narration), summary=view.text(summary+"\n"+action+"\n"+narration)[-1800:])
    if mode() != "groq":
        raise ModelError("Set STORYTELLER_MODE to demo or groq in .env.")
    outcomes = [{**o,"consequences":[e for e in o.get("consequences",[]) if e["status"]=="applied"]} for o in resolution.outcomes]
    for outcome in outcomes:
        if outcome.pop("rejected", False):
            outcome["message"] = outcome["message"].removeprefix("No changes applied: ")
        # Send the description once. The save also retains the UI message.
        outcome.pop("discretionary", None)
        if outcome.get("command",{}).get("type")=="social":
            outcome["command"]={k:v for k,v in outcome["command"].items() if k!="reason"}
        force = outcome.pop("force_review", None)
        if force:
            outcome["force_result"] = {k:force[k] for k in ("base","adjustment","final")}
        review=outcome.pop("modifier_review",None)
        if review and review["checks"]:
            outcome["modifiers"]=[{"accepted":c["accepted"],"reason":c["reason"],"resource":c["required_resource"]} for c in review["checks"]]
    memory = Memory(scene, resolution.state, known | discovered, history)
    summary = memory.filter_summary(summary)
    scene=visible_world(scene,known | discovered | set(resolution.state["inventory"]))
    origin = visible_world(starting_scene, known | discovered | set(state["inventory"]))
    before = local_state(state, origin)
    after = local_state(resolution.state, scene)
    # Include changed local fields only, avoiding a second copy of unchanged inventory etc.
    context = {
        "state_before": {k:v for k,v in before.items() if k == "location" or v != after.get(k)},
        "action_outcomes": outcomes,
        "resolved_changes": trace["resolved_changes"],
        "state_after": after,
        "entity_facts": memory.facts,
        "rules_version": RULES_VERSION,
    }
    moved = state["location"] != resolution.state["location"]
    # Room descriptions and actors can change during resolution too.
    if moved:
        world_label = "Destination AFTER movement"
        snapshot = resolution.state
    else:
        world_label = "Scene BEFORE this attempt"
        scene = origin
        snapshot = state
    world = {k:v for k,v in scene.items() if not k.startswith("_") and k not in {"entity_facts", "initial_state", "opening", "action_reactions","contact_sounds","item_uses"}}
    if "npcs" in world:
        world["npcs"] = [{k:v for k,v in npc.items() if k not in ("author_only_secret","agency")}
                         for npc in world["npcs"] if npc["location"] == snapshot["location"]]
    world["features"] = {k:{field:value for field,value in v.items() if field not in ("discretionary","integrity","guard","portable","attachment","alternatives","target_names","attached_to","floor","detached","unlocked","after_pickup","pickup_names","reactions","discovery")}
                         for k,v in features_for(scene, snapshot).items()}
    chat = [{"role":"system", "content":PROMPT+"\n"+NARRATOR_PROMPT},
            {"role":"system", "content":world_label+":\n"+json.dumps(world,separators=(",",":"),ensure_ascii=False)},
            {"role":"system", "content":"Past context only. Do not reenact it:\n"+(summary or starting_scene["opening"])}]
    chat.append({"role":"system", "content":"Current turn in order: state_before (location and changed fields only), action_outcomes and resolved_changes happening NOW, then state_after and entity_facts at the END.\n"+json.dumps(context,separators=(",",":"),ensure_ascii=False)})
    if moved:
        departure, arrival = state["location"], resolution.state["location"]
        chat.append({"role":"system","content":f"Travel this turn starts in {departure} and ends in {arrival}. "
                     f"Describe arrival in {arrival}. End both prose and summary there. No return trip."})
    if rejected:
        chat.append({"role":"system","content":"The entire attempt failed. Show only the attempt and immediate "
                     "obstacle in natural prose. Do not quote diagnostics, invent success or change the scene."})
    chat.append({"role":"user", "content":action})
    reply = call_model("narrate", view.project(chat), NarratedTurn, trace)
    if rejected:
        # Never store model-invented effects from a rolled-back turn in the summary.
        prose = reply.narration
        if "no changes applied:" in prose.casefold():
            prose = "You try, but get no further."
        return NarratedTurn(narration=view.text(prose), summary=view.text(summary or starting_scene["opening"])[:1800])
    if moved:
        reverse = reversed_route(reply.narration, departure, arrival)
        if reverse or reversed_route(reply.summary, departure, arrival):
            trace["continuity_fallback"] = "Reversed travel. Restored the resolved route."
            facts = " ".join(o["message"] for o in outcomes)
            prose = facts if reverse else reply.narration
            reply = NarratedTurn(narration=prose[:8000], summary=(summary + " " + facts)[-1800:])
    reply = check_continuity(reply, outcomes, summary, trace)
    prose = reply.narration
    for outcome in outcomes:
        cmd = outcome.get("command", {})
        if cmd.get("type") == "social" and cmd.get("response") == "introduce":
            actor = next(n for n in cast["npcs"] if n["id"] == cmd["actor"])
            if actor["name"].casefold() not in prose.casefold():
                prose = outcome["message"] + " " + prose
    return NarratedTurn(narration=view.text(prose)[:8000], summary=view.text(reply.summary)[:1800])
