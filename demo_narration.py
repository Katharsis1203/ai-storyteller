"""Offline narration fixtures. Live model instructions never include these canned replies."""
from force import features_for


def _cell_text(scene, resolution, action, discovered, applied):
    state = resolution.state
    descriptions = scene.get("_zone", {}).get("rooms", {}).get("cell", {}).get("descriptions", ())
    changed = any(state["flags"].get(d["when"]) for d in descriptions)
    defaults = {
        "wait": "Another drop strikes the floor. The silence stretches out again.",
        "observe": scene["locations"]["cell"]["description"] if changed else
                   "No light reaches you. The air smells of mildew. Water ticks against the bare stone.",
    }
    narration = " ".join(dict.fromkeys(defaults.get(o.get("command", {}).get("type"), o["message"])
                                        for o in applied))
    if discovered and any(o.get("command", {}).get("type") == "observe" for o in applied):
        features = features_for(scene, state)
        narration += " " + " ".join(features.get(k, {}).get("touch", "") for k in sorted(discovered))
    elif not resolution.events:
        features = features_for(scene, state)
        sensory = {
            "i listen in the dark": "Between the sounds of your own breathing, you hear water dripping into a shallow pool in one corner.",
            "i feel along the wall": "Your fingertips follow a shallow seam between two blocks of stone. Cold water runs down your wrist.",
            "i feel along the back left corner near the floor": features.get("loose_brick", {}).get("touch", "Your fingers meet the wall."),
            "i feel along the door": features.get("rusted_bar", {}).get("touch", "Your fingers meet the door."),
            "i follow the sound of dripping water": features.get("floor_channel", {}).get("touch"),
            "i feel under the door": features.get("threshold", {}).get("touch"),
        }
        detail = " ".join(features.get(k, {}).get("touch", "") for k in sorted(discovered)).strip()
        narration = sensory.get(action.lower().strip().rstrip(".!?")) or detail or narration
    return narration or "The cell is cold and utterly dark."


def demo_narration(scene, resolution, previous_location, action, discovered):
    state = resolution.state
    here = state["location"]
    applied = [o for o in resolution.outcomes if o["status"] not in ("flavor_only", "narrative_only")]
    receipts = [o["message"] for o in applied]
    if here != previous_location:
        narration = " ".join(receipts)
    elif here == "cell":
        narration = _cell_text(scene, resolution, action, discovered, applied)
    elif here == "inn":
        narration = " ".join(receipts) or "The messenger waits by the hearth while Senna and Elara watch the room."
    else:
        narration = " ".join(msg for msg in receipts if msg != "No tracked state changes.")
        narration = narration or scene["locations"][here]["description"]
        dropped = [scene["items"].get(k, k.replace("_", " "))
                   for k, loc in state.get("floor_locations", {}).items() if loc == here]
        if dropped and not resolution.events:
            narration += " On the floor you see " + ", ".join(dropped) + "."

    for outcome in applied:
        command = outcome.get("command", {})
        if command.get("type") == "social" and outcome["status"] == "applied":
            actor = next((n for n in scene["npcs"] if n["id"] == command["actor"]), {})
            demo = actor.get("agency", {}).get("demo", {})
            key = "neutral" if command["response"] == "speak" else command["response"]
            if key in demo:
                narration += " " + demo[key]
    return narration
