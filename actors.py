"""Local actor identity and bounded physical impacts. No scripted NPC responses."""
import re

INJURY_GUIDE = {
    "trivial": {"damage": 1, "examples": "A light knock against stone or a shallow scrape."},
    "minor": {"damage": 3, "examples": "An uncontrolled seated fall onto stone or a solid collision with a wall."},
}

DEFAULT_HEALTH = 12


def normalized(name):
    return " ".join(re.split(r"[\s_-]+", name.strip().casefold())).removeprefix("the ")


def resolve_name(name, world, state=None):
    """Only unique local aliases may select an actor. Preserve non-actor IDs."""
    if not name:
        return name
    candidates = world.get("npcs", [])
    if state is not None:
        candidates = [n for n in candidates if
                      state.get("actor_locations", {}).get(n["id"], n["location"]) == state["location"]]
    if any(n["id"] == name for n in candidates):
        return name
    if name in world.get("features", {}) or name in world.get("items", {}):
        return name
    label = normalized(name)
    ids = {n["id"] for n in candidates if label in {
        normalized(alias) for alias in (n["id"], n["name"], *n.get("agency", {}).get("names", []))}}
    if len(ids) > 1:
        raise ValueError("More than one person answers to that name.")
    return next(iter(ids), name)


def canonical(command, world, state=None):
    if command["type"] == "give" and command.get("source") not in (None,"player","floor"):
        command = {**command,"source":resolve_name(command["source"],world,state)}
    key = {"social":"actor", "give":"target", "throw":"target", "apply_force":"target"}.get(command["type"])
    if key and command.get(key):
        return {**command, key:resolve_name(command[key], world, state)}
    return command


def contact_key(command, world):
    if command["type"] == "apply_force" and any(
            npc.get("agency") and npc["id"] == command["target"] for npc in world.get("npcs", [])):
        return command["target"], command["method"], command["tool"]
    return None


def health(npc, state):
    return state.get("actor_health", {}).get(npc["id"], npc["agency"].get("max_health", DEFAULT_HEALTH))


def condition(hp):
    return "dead" if hp == 0 else "unconscious" if hp <= 3 else "conscious"


def able(npc, state):
    return npc["agency"].get("able", True) and condition(health(npc, state)) == "conscious"


def impact(npc, state, command, score, projectile):
    agency = npc["agency"]
    name = npc["name"]
    if command["method"] not in ("strike", "charge"):
        raise ValueError("You cannot move them that way.")
    if agency.get("released") and not state["flags"].get(agency["released"]):
        raise ValueError("A barrier separates you from " + name + ".")
    if not agency.get("within_reach", True) and not projectile:
        raise ValueError(name + " is out of reach.")
    before = health(npc, state)
    if before == 0:
        raise ValueError(name + " is already dead.")
    resistance = agency.get("impact_resistance", 1)
    effective = score - resistance + 1
    if not command.get("tool") and command["method"] == "strike":
        effective -= 1
    damage = 0 if effective < 1 else INJURY_GUIDE["trivial" if effective == 1 else "minor"]["damage"]
    after = max(0, before - damage)
    if after != before:
        state.setdefault("actor_health", {})[npc["id"]] = after
    if agency.get("hostility"):
        state["flags"][agency["hostility"]] = True
        for field in ("permission","agreement"):
            if agency.get(field):
                state["flags"][agency[field]] = False
    status = condition(after)
    message = (f"The blow hurts {name}." if damage else f"The blow fails to hurt {name}.")
    if status != "conscious":
        message += f" {name} is {status}."
    return message, dict(source="actor", force=score, resistance=resistance,
                         circumstances=["Inherited throw force " + str(score)] if projectile else [],
                         damage=before-after, health=after, condition=status)
