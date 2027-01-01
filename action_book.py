"""One public description of what the player can attempt, shared by reader and server."""
import re
from dataclasses import dataclass, field

import zone
from force import EFFORT, THROW_FORCE
from identity import IdentityView, acquainted
from objects import MATERIAL_WORDS, eligible, inferred_subjects, item_key, ordinary_material, recover_loose_item
from perception import visible_world
from relationships import placement
from settings import WORLDS


def ref(key, label, role, optional=False):
    return dict(key=key, label=label, role=role, optional=optional)


def text(key, label, limit):
    return dict(key=key, label=label, limit=limit, optional=True)


def choices(key, label, values):
    return dict(key=key, label=label, choices=list(values))


# Order determines which field a passage click fills first. Only player intent
# belongs here. Ownership, consequences, NPC decisions and modifiers stay private.
effort = choices("effort", "Effort", THROW_FORCE)
approach = text("approach", "Describe your approach", 400)
tool = ref("tool", "Use an item", "held", True)
item = ref("item", "Item", "held")
BLUEPRINTS = {
    "observe": ("Examine", [ref("target", "Subject", "look", True), text("focus", "Look more closely at", 100)]),
    "talk": ("Speak to", [ref("target", "Listener", "person"), text("speech", "Your words", 240)]),
    "pickup": ("Pick up", [ref("target", "Object", "pickup")]),
    "extract": ("Collect a sample", [ref("source", "Source", "sample"),
                                     dict(key="material", label="Material", limit=30, hint="What are you gathering?"),
                                     tool, ref("container", "Container", "held", True)]),
    "apply_force": ("Apply force", [ref("target", "Target", "force"), choices("method", "Method", EFFORT),
                                    effort, tool, approach]),
    "throw": ("Throw", [item, ref("target", "Aim at", "force", True), effort, approach]),
    "give": ("Give", [item, ref("target", "Recipient", "person")]),
    "drop": ("Put down", [item]),
    "reposition": ("Reposition", [ref("target", "Object", "movable"), choices("relation", "Position",
                                 ("on", "beside", "under")), ref("destination", "Place", "anchor")]),
    "interact": ("Interact", [ref("target", "Interaction", "use"), tool]),
    "move": ("Go to", [ref("target", "Destination", "exit")]),
    "wait": ("Wait", []),
}


@dataclass
class ActionBook:
    entities: dict = field(default_factory=dict)
    keys: dict = field(default_factory=dict)

    def add(self, token, key, name, roles, terms=(), **details):
        self.keys[token] = key
        self.entities[token] = dict(name=name, roles=roles, terms=list(dict.fromkeys(terms)), **details)

    def public(self):
        return dict(limit=6, entities=self.entities, actions={
            kind: dict(name=name, fields=fields) for kind, (name, fields) in BLUEPRINTS.items()
        })


def catalog(scene, state):
    here = state["location"]
    world = visible_world(scene.world, scene.known)
    room = world["locations"][here]
    full = WORLDS[here]
    view = IdentityView(full, state)
    book = ActionBook()
    book.add("player", "player", "Myself", ["sample"])
    for key in sorted(room.get("hard_surfaces", {})):
        name = key.replace("_", " ")
        book.add(key, key, name, ["look", "force", "anchor", "sample"], [name, name + "s"])
    for key, feature in sorted(world.get("features", {}).items()):
        if key in state["item_owners"]:
            continue
        if feature.get("attachment", {}).get("location", feature.get("location", here)) != here:
            continue
        name = world["items"].get(key, key.replace("_", " "))
        roles = ["look", "sample"]
        if feature.get("attachment") or feature.get("surface"):
            roles.append("force")
        if feature.get("portable") or feature.get("attachment"):
            roles.append("pickup")
        terms = [name, *feature.get("target_names", []), *feature.get("pickup_names", [])]
        book.add(key, key, name, roles, terms)
    for key, owner in sorted(state["item_owners"].items()):
        held = owner == "player" and key in state["inventory"]
        if not held and (owner != "floor" or placement(state, world, key).get("located_in") != here):
            continue
        obj = state["objects"].get(key)
        if not obj and key not in world["items"]:
            continue
        name = obj["name"] if obj else world["items"][key]
        roles = ["look", "sample", "held" if held else "pickup"]
        if obj and obj["condition"] == "intact":
            roles.append("movable")
            if not held:
                roles.extend(["force", "anchor"])
        terms = [name, *world.get("features", {}).get(key, {}).get("pickup_names", [])]
        book.add(key, key, name, roles, terms)
    for key, prop in world.get("_props", {}).items():
        if eligible(key, scene.world, state) and key not in book.entities:
            roles = ["look", "force", "anchor", "sample"]
            if prop["size"] in ("small", "medium"):
                roles.extend(["pickup", "movable"])
            book.add(key, key, prop["name"], roles, [prop["name"]])
    # Older narrations may describe a grounded loose object without a prop record.
    for key in sorted(inferred_subjects(" ".join(scene.memory.narration))):
        if (key not in book.entities and ordinary_material(key)
                and recover_loose_item(key, scene.world, state)):
            book.add(key, key, key, ["look", "pickup", "force"], [key])
    for npc in zone.actors(world, state):
        key = npc["id"]
        title = npc.get("unknown_name", "the stranger").removeprefix("the ")
        name = npc["name"] if acquainted(npc, state) else title
        book.add(view.text(key), key, name, ["look", "person", "force"], [title, name])
    if "_zone" in world:
        for key in room.get("exits", []):
            name = full["locations"][key].get("travel_name", full["locations"][key]["name"])
            book.add("exit:" + key, key, name, ["exit"], [name, key.replace("_", " ")])
        options = zone.options(state, world)
        for index, (key, spec) in enumerate(zone.config(world, here).get("mechanisms", {}).items()):
            public = spec.get("interaction")
            if key in options and public and not state["flags"].get(spec["flag"]):
                book.add(f"use:{index}", key, public["name"], ["use"], public["terms"],
                         tool=public.get("tool", False))
    return book


def selected_reference(token, scene, state, role):
    """Selection is a quote, never a material, permission or new object record."""
    quote = token.removeprefix("text:").strip()
    world = scene.world
    sources = world["_recent_narration"]
    # Travel is a boundary for loose props. The arrival description is still
    # available for examination without inheriting items from the previous room.
    if role == "look":
        sources = [*sources, world["locations"][state["location"]]["description"]]
    if not 1 <= len(quote) <= 80 or not any(
            re.search(r"(?<!\w)" + re.escape(quote) + r"(?!\w)", s, re.I) for s in sources):
        raise ValueError("Select a phrase from a recent passage in this room.")
    if role == "look":
        return None, quote
    if role not in ("pickup", "force") or not re.fullmatch(r"[\w' -]+", quote):
        raise ValueError("Choose an available object.")
    words = re.sub(r"^(?:an?|the|some) +", "", quote.casefold()).split()
    if len(words) > 1 and any(words[0] in names for names in MATERIAL_WORDS.values()):
        words.pop(0)
    key = item_key(" ".join(words))
    if not 2 <= len(key) <= 60 or not eligible(key, world, state) or not ordinary_material(key.replace("_", " ")):
        raise ValueError("Choose a known target or another ordinary object from the passage.")
    # The existing pickup and surface resolvers still require evidence in local memory.
    return key, quote
