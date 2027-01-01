"""Primary commands on a provisional state. Effects and ledger writes live in rules."""
import re

import zone
from extraction import ExtractCommand, extract
from force import resolve_force, surface_profile
from objects import (
    eligible, item_key, ordinary_find, pickup_key, promote, prop_record, recover_loose_item, sample_options,
)
from relationships import assign_item, follow_owner, place_on_floor, placement


CATALOG = {"meal": {"price": 2}, "beer": {"price": 1}}
INJURIES = {"stub_toe": 1, "paper_cut": 1, "hot_kettle": 5}
RECOVERY = {"healing_leaf": 2, "hearth_rest": 5}
CELL_ACTIONS = ("wait", "observe", "stub_toe", "injury")


def _scene(state, command, world):
    result = zone.resolve(state, command, world)
    if command["type"] == "move":
        follow_owner(state, "player", state["location"])
    elif command["type"] == "social":
        actor = command["actor"]
        destination = state.get("actor_locations", {}).get(actor, state["location"])
        if destination != state["location"]:
            follow_owner(state, actor, destination)
    return result


def _reposition(state, command, world):
    key, anchor = item_key(command["target"]), item_key(command["destination"])
    if (anchor == "floor" and command["relation"] == "on" and key in state["inventory"]
            and state["item_owners"].get(key) == "player" and key in world["items"]):
        place_on_floor(state, key)
        return f"You put the {world['items'][key]} on the floor."
    here = state["location"]
    room = world["locations"][here]
    props = world.get("_props", {})
    anchors = {"floor", *room.get("hard_surfaces", {}), *props}
    anchors.update(k for k, obj in state["objects"].items()
                   if obj["location"] == here and state["item_owners"].get(k) == "floor")
    if not anchor or key == anchor or anchor not in anchors:
        raise ValueError("There is no suitable place there.")
    obj = state["objects"].get(key)
    if not obj and key in props and eligible(key, world, state):
        obj = prop_record(key, props[key], state, "soft object")
    elif not obj or state["item_owners"].get(key) not in ("floor", "player"):
        raise ValueError("That object is not free to move.")
    if obj["location"] != here or obj.get("properties", {}).get("size") in ("fixed", "large"):
        raise ValueError("You cannot shift it that way.")
    position = command["relation"] + " the " + anchor.replace("_", " ")
    state["objects"][key] = obj
    place_on_floor(state, key, position=position)
    return f"You put the {obj['name']} {position}."


def _searched_prop(target, candidate, action):
    if (ordinary_find(target, candidate)
            and re.search(r"\b(?:look for|search|find|seek|scour|rummage)\b", action, re.I)
            and re.search(r"\b" + re.escape(target.replace("_", " ")) + r"\b", action, re.I)
            and not re.search(r"\b(?:conjure|summon|wish|pretend|imagine|magical|enchanted|master key)\b", action, re.I)):
        return candidate


def _loose_object(state, command, world, action):
    """Return a verified record for a pickup, promoting only a grounded prop."""
    target = command["target"]
    if target in state["objects"]:
        obj = state["objects"][target]
        if (obj["location"] != state["location"] or obj["condition"] != "intact"
                or state["item_owners"].get(target) != "floor"):
            raise ValueError("That object is no longer available.")
        return obj
    if eligible(target, world, state):
        prop = world.get("_props", {}).get(target) or _searched_prop(target, command.get("discovery"), action)
        if prop:
            return prop_record(target, prop, state, "soft object")
        profile = surface_profile(command, world, state)
        if profile and profile[1] in ("scene", "recent narration"):
            return promote(state, target, *profile, world=world)
        if obj := recover_loose_item(target, world, state):
            return obj
    raise ValueError("There is no such loose item here to pick up.")


def _collect(state, command, world, recipient, action=""):
    """A player pickup and an NPC taking an item share one availability check."""
    target = command["target"]
    if recipient == "player":
        sample = sample_options(action, world).get(item_key(target))
        if sample:
            command["target"] = item_key(sample["name"])
            request = ExtractCommand(type="extract", source="player", name=sample["name"],
                                     material=sample["material"])
            return extract(state, request.model_dump(), world, action)
    if target not in world["items"] and target not in world.get("features", {}):
        target = command["target"] = pickup_key(target, world, state)
    owner = state["item_owners"].get(target)
    if owner == "player":
        raise ValueError("You are already carrying that item.")
    feature = world.get("features", {}).get(target, {})
    if target in world["items"]:
        if feature.get("portable") and owner is None and feature.get("location") == state["location"]:
            zone.check_access(state, world, feature, item=target)
            message = "You take the " + world["items"][target] + "."
        elif owner == "floor" and placement(state, world, target).get("located_in") == state["location"]:
            message = f"You pick up the {world['items'][target].lower()}."
        else:
            raise ValueError("There is no such loose item here to pick up.")
    else:
        obj = _loose_object(state, command, world, action)
        if obj.get("properties", {}).get("size") in ("fixed", "large"):
            raise ValueError("You cannot lift that away.")
        state["objects"][target] = obj
        message = f"You pick up the {obj['name']}."
    assign_item(state, target, recipient)
    return message


def _present(state, world, actor):
    return any(n["id"] == actor and n.get("location") == state["location"] for n in world["npcs"])


def _recipient_name(state, world, actor):
    if actor == "player":
        return "you"
    if actor == "floor":
        return "the ground"
    if "_zone" in world:
        npc = zone.present(world, state, actor)
        profile = zone.profile(npc, state)
        if not profile["able"] or profile["confined"] or not profile["within_reach"]:
            raise ValueError("They cannot exchange items right now.")
        return npc["name"]
    if _present(state, world, actor):
        return actor
    raise ValueError("The recipient is not a known NPC present here.")


def _give(state, command, world):
    item, target = command["item"], command["target"]
    source = command.get("source", "player")
    if source == target or target == "floor":
        raise ValueError("Choose a different recipient.")
    giver = _recipient_name(state, world, source)
    receiver = _recipient_name(state, world, target)
    if source == "floor":
        if item not in world["items"] and item != item_key(item):
            raise ValueError("Use the local item identifier.")
        pickup = dict(type="pickup", target=item)
        _collect(state, pickup, world, target)
        item = command["item"] = pickup["target"]
    else:
        if source != "player" and item not in state["objects"]:
            raise ValueError("That item requires its own release or access rules.")
        if state["item_owners"].get(item) != source:
            raise ValueError("You do not own that item." if source == "player" else "That item is unavailable.")
    name = state["objects"].get(item, {}).get("name") or world["items"].get(item)
    if not name:
        raise ValueError("That item is unavailable.")
    if source == "floor":
        return f"You pick up the {name}." if target == "player" else f"{receiver} picks up the {name}."
    assign_item(state, item, target)
    if source == "player":
        return f"You give the {name} to {receiver}."
    return f"{giver} gives the {name} to {receiver}."


def _injury(state, command, world):
    kind = command["type"]
    if kind in INJURIES:
        if kind == "paper_cut" and "letter" not in state["inventory"]:
            raise ValueError("You need the letter before it can cause a paper cut.")
        return kind.replace("_", " ").capitalize() + "."
    surfaces = world["locations"][state["location"]].get("hard_surfaces", {})
    surface = command["surface"]
    if surface not in surfaces or "injury" not in world.get("_zone", {}).get("guides", []):
        raise ValueError("That impact surface is unavailable here.")
    return f"{command['severity'].capitalize()} {command['cause']} against the {surfaces[surface]} {surface}."


def _buy(state, command, world):
    quantity = command["quantity"]
    if not 1 <= quantity <= 10:
        raise ValueError("Quantity must be from 1 to 10.")
    cost = CATALOG[command["product"]]["price"] * quantity
    if state["silver"] < cost:
        raise ValueError("You do not have enough silver.")
    state["silver"] -= cost
    return f"Purchased and consumed {quantity} {command['product']}(s) for {cost} silver."


def _recover(state, command, world):
    if state["health"] == state["max_health"]:
        raise ValueError("You are already at full health; no recovery resource was consumed.")
    leaf = command["type"] == "use_leaf"
    if leaf:
        owner = state["item_owners"].get("healing_leaf")
        if owner not in {"player", "elara"} or (owner == "elara" and not _present(state, world, "elara")):
            raise ValueError("No available healing leaf. The registered leaf is single-use.")
        assign_item(state, "healing_leaf", "consumed")
    amount = min(state["max_health"] - state["health"], RECOVERY["healing_leaf" if leaf else "hearth_rest"])
    state["health"] += amount
    return f"Recovered {amount} health using {'the healing leaf' if leaf else 'hearth rest'}."


def _challenge(state, command, world):
    kind = command["type"]
    if kind == "read_letter":
        if "letter" not in state["inventory"]:
            raise ValueError("You do not hold the letter.")
        return "You read the letter; no tracked changes."
    if not state["flags"]["challenge_delivered"]:
        if state["item_owners"].get("letter") != "messenger" or not _present(state, world, "messenger"):
            raise ValueError("The messenger cannot deliver that letter.")
        assign_item(state, "letter", "player")
        state["flags"]["challenge_delivered"] = True
    elif kind == "take_letter":
        raise ValueError("That letter has already been delivered.")
    if kind == "accept_challenge":
        if state["flags"]["challenge_accepted"]:
            raise ValueError("The challenge is already accepted.")
        state["flags"]["challenge_accepted"] = True
        return "Challenge accepted."
    return "The messenger handed you the sealed challenge."


def _return_sword(state, command, world):
    if state["item_owners"].get("longsword") != "senna" or not _present(state, world, "senna"):
        raise ValueError("Senna does not hold the sword here.")
    assign_item(state, "longsword", "player")
    return "Senna returned your longsword under the tavern's return rule."


_SHARED = {
    "move": _scene, "interact": _scene, "social": _scene,
    "give": _give, "reposition": _reposition,
    "injury": _injury, "stub_toe": _injury,
}
_INN = {
    "paper_cut": _injury, "hot_kettle": _injury, "buy": _buy,
    "hearth_rest": _recover, "use_leaf": _recover, "return_sword": _return_sword,
    "read_letter": _challenge, "take_letter": _challenge, "accept_challenge": _challenge,
}


def apply_command(state, command, world, *, modifiers=(), action=""):
    """Dispatch a validated primary request. Throw chains are managed by resolve_root."""
    kind = command["type"]
    if kind in {"wait", "observe"}:
        return "No tracked state changes."
    if state["health"] == 0:
        raise ValueError("You need help at zero health; this action cannot be performed.")
    if kind == "apply_force":
        return resolve_force(state, command, world, modifiers=modifiers, action=action)
    if kind == "pickup":
        return _collect(state, command, world, "player", action)
    if kind == "extract":
        return extract(state, command, world, action)
    if kind in _SHARED:
        return _SHARED[kind](state, command, world)
    if "_zone" in world:
        raise ValueError("That action is unavailable here.")
    if kind in _INN:
        return _INN[kind](state, command, world)
    raise ValueError("This action has no registered handler.")
