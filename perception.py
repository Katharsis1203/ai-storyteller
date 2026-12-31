"""Separate searchable scenery from facts learned in committed turns."""
import re


def known_features(game):
    state = game["state"]
    known = set(state["inventory"])
    known.update(game.get("discoveries", ()))
    known.update(k for k, room in state.get("floor_locations", {}).items() if room == state["location"])
    for turn in game.get("change_log", []):
        for outcome in turn["outcomes"]:
            known.update(outcome.get("discoveries", []))
    return known


def inspection_options(world, action):
    """Only offer inspectable features of a named subject to the interpreter."""
    options = {}
    for key, feature in world.get("features", {}).items():
        discovery = feature.get("discovery", {})
        if discovery.get("visibility") != "on_inspection":
            continue
        parent = feature.get("attached_to", "").replace("_", " ")
        if (parent and re.search(r"\b" + re.escape(parent) + r"\b", action, re.I)
                or re.search(discovery["reference"], action, re.I)):
            options[key] = discovery.get("discretionary", "Requires close examination.")
    return options


def explored(world, action, proposed=()):
    found = set()
    for clause in re.split(r"[.!?;\n]", action.casefold()):
        if re.search(r"\b(remember\w*|earlier|yesterday|not|never|if|might|would|could|later|tomorrow|without|imagine\w*|don't|don’t)\b", clause):
            continue
        options = inspection_options(world, clause)
        if re.search(r"\b(examin\w*|inspect\w*|look(?:ing)? (?:at|for|over)|feel\w*|search\w*|explor\w*)\b", clause):
            found.update(options)
        found.update(options.keys() & set(proposed))
        for key, feature in world.get("features", {}).items():
            discovery = feature.get("discovery")
            if discovery and discovery.get("wall"):
                directions = set(re.findall(r"\b(north|south|east|west)(?:ern)?\s+wall\b", clause))
                if directions and discovery["wall"] not in directions:
                    continue
            if discovery and discovery.get("requires") and all(re.search(pattern, clause) for pattern in discovery["requires"]):
                found.add(key)
    return found


def target_hints(scene, state, action):
    """Match named fixtures and still-attached alternatives."""
    features = scene.get("features", {})
    hints = {}
    for key, feature in features.items():
        for name in feature.get("target_names", []):
            if re.search(r"\b"+re.escape(name)+r"\b",action,re.I):
                hints[name] = key
        alternatives = feature.get("alternatives")
        if alternatives and key in state["item_owners"]:
            match = re.search(alternatives["reference"],action,re.I)
            if match:
                for sibling in alternatives["targets"]:
                    if sibling in features and sibling not in state["item_owners"]:
                        hints[match[0].casefold()] = sibling
                        break
    return hints


def visible_world(world, known, action=""):
    """Exact references may identify a target without disclosing other fixtures."""
    if not world.get("features"):
        return world
    visible = set(known)
    for key,feature in world["features"].items():
        rule = feature.get("discovery")
        if not rule or (action and re.search(rule["reference"], action, re.I)):
            visible.add(key)
    return {**world,
            "features":{k:v for k,v in world["features"].items() if k in visible},
            "items":{k:v for k,v in world["items"].items() if k not in world["features"] or k in visible},
            "item_uses":{k:v for k,v in world.get("item_uses",{}).items() if k in visible}}


def clean_history(text, world, known):
    hidden = [f["discovery"]["reference"] for k,f in world.get("features",{}).items()
              if k not in known and "discovery" in f]
    return " ".join(s for s in re.split(r"(?<=[.!?])\s+|\n+",text)
                    if not any(re.search(pattern,s,re.I) for pattern in hidden))


def contact_sound(world, state, action):
    """Exact sound-only gestures with a verified held object."""
    match = re.fullmatch(
        r"(?:i )?(?:ring|tap|bang|rattle|knock on) (?:the )?([a-z ]+?) with (?:the |my )?([a-z ]+?)"
        r"(?:,? (?:creat\w*|mak\w*) (?:a lot of |some )?noise)?[.!]?", action.strip().casefold())
    if not match:
        return None
    surface, tool = match.groups()
    for key in state["inventory"]:
        names = world.get("features",{}).get(key,{}).get("pickup_names",[])
        if tool in names or tool == world["items"].get(key,"").casefold():
            return world.get("contact_sounds",{}).get(state["location"],{}).get(surface)
