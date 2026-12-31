"""Validate an ordinary material yield and create a real, transferable item."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

import zone
from objects import (EXCLUDED, MATERIAL_WORDS, PERSONAL_MATERIALS, Prop, eligible, item_key,
                     material_family, ordinary_find, placed, prop_record)
from perception import target_hints, visible_world
from relationships import assign_item, placement


class ExtractCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    type: Literal["extract"]
    source: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=2, max_length=50, pattern=r"^[\p{L}][\p{L}0-9 '-]*$")
    material: str = Field(min_length=2, max_length=36, pattern=r"^[\p{L}][\p{L} -]*$")
    cost: Literal["sample", "wear", "consume"] = "sample"
    tool: str | None = Field(default=None, min_length=1, max_length=100)
    container: str | None = Field(default=None, min_length=1, max_length=100)
    liquid: bool = False

    @field_validator("source", "tool", "container")
    @classmethod
    def identifier(cls, name):
        if name is None:
            return None
        if not (key := item_key(name)):
            raise ValueError("Missing source or equipment name.")
        return key


# The model names each yield. These checks cover common equipment requirements.
LIQUIDS = {"water", "oil", "milk", "sap", "sweat", "saliva", "tears", "ink", "wine", "beer"}
HARD = {"iron", "glass", "stone", "brick", "ceramic"}
CUT = re.compile(r"\b(?:cut|slice|carve|saw|snip|chisel|whittle)\w*\b", re.I)
TEAR = re.compile(r"\b(?:tear|rip|shred|split|rend)\w*\b", re.I)
SHARP = re.compile(r"\b(?:knife|blade|scissors|saw|sharp|chisel|dagger|axe|longsword|sword)\b")
VESSEL = re.compile(r"\b(?:cup|bowl|bottle|jug|flask|jar|bucket|mug|vial|pot|waterskin|canteen)\b")
KNOWN_MATERIALS = frozenset(word for group in MATERIAL_WORDS.values() for word in group)


def _supports(material, text):
    """Allow new materials by name, including surface deposits and known synonyms."""
    text = text.casefold().replace("_", " ")
    return (material_family(material) in {material_family(word) for word in re.findall(r"\w+", text)}
            or bool(re.search(r"\b" + re.escape(material) + r"(?:ed|y|s)?\b", text)))


def _scene_source(world, state, key, material, action):
    """Use a named, local detail from the scene or earlier narration, never this input."""
    room = world["locations"][state["location"]]
    if not eligible(key, world, state):
        return None
    claimed = set(world.get("_player_introduced", ())) | set(world.get("_player_claims", ()))
    recent = () if claimed.intersection(key.split("_")) else world.get("_recent_narration", ())
    name = key.replace("_", " ")
    noun = re.compile(r"\b" + re.escape(name) + r"s?\b", re.I)
    for text in [*reversed(recent), room.get("description", "")]:
        text = re.sub(r'["“][^"”]*["”]', ". ", text)
        for clause in reversed(re.split(r"[.!?;\n,]|\b(?:and|beside|next to)\b", text.casefold())):
            if not (match := noun.search(clause)) or re.search(r"\b(?:claims?|says?|asks?|mentions?)\b", clause):
                continue
            if EXCLUDED.search(clause) or re.search(r"\b(?:removed|consumed|takes|took|carried away)\b", clause):
                return None
            carried = re.search(r"\byou (?:are )?(?:wear|carry|hold)(?:ing)?\b", clause[:match.start()])
            if not carried and re.search(r"\b(?:wears?|carries|holds?|wearing|carrying|holding)\b", clause):
                return None
            # An untyped source can yield an inferred material. Never override a
            # conflicting material or infer the existence of the source itself.
            if not _supports(material, clause) and (not noun.search(action)
                    or KNOWN_MATERIALS.intersection(clause.split())):
                return None
            if carried:
                return "player"
            return "floor" if placed(name, clause) else "scenery"
    return None


def _promote_source(state, key, prop, owner):
    obj = prop_record(key, prop, state, "soft object")
    state["objects"][key] = obj
    assign_item(state, key, owner, position=prop.get("position"))
    return obj


def _source(state, world, cmd, action):
    key, material = cmd["source"], cmd["material"]
    if key == "player":
        if (material not in world.get("personal_materials", PERSONAL_MATERIALS)
                or not re.search(r"\bmy (?:own )?" + re.escape(material) + r"\b", action, re.I)):
            raise ValueError("You have no such personal material to gather.")
        return None

    here = state["location"]
    owner = state["item_owners"].get(key)
    if owner and owner not in ("player", "floor"):
        raise ValueError("That source isn't available to you.")
    obj = state["objects"].get(key)
    if owner == "floor" and placement(state, world, key).get("located_in") != here:
        raise ValueError("That source isn't here.")
    if obj:
        if obj["condition"] != "intact" or obj["location"] != here:
            raise ValueError("That source is no longer usable here.")
        facts = [obj["material"], *obj.get("discretionary", ())]
    elif key in world.get("features", {}):
        feature = world["features"][key]
        attachment = feature.get("attachment", {})
        known = set(world.get("_facts", {})) | set(target_hints(world, state, action).values())
        if not owner and (attachment.get("location", feature.get("location", here)) != here
                          or key not in visible_world(world, known, action)["features"]):
            raise ValueError("You can't find that source here.")
        if not owner:
            zone.check_access(state, world, feature, item=key)
        facts = [world["items"].get(key, ""), feature.get("material", ""),
                 feature.get("surface", ""), attachment.get("material", ""),
                 feature.get("condition", ""), feature.get("touch", ""), *feature.get("discretionary", ())]
    elif key in world.get("items", {}):
        if not owner:
            raise ValueError("You don't have that item.")
        facts = [world["items"][key], world.get("entity_facts", {}).get(key, {}).get("material", "")]
    elif key in world["locations"][here].get("hard_surfaces", {}):
        facts = [world["locations"][here]["hard_surfaces"][key]]
    elif key in world.get("_props", {}) and eligible(key, world, state):
        prop = world["_props"][key]
        facts = [prop["material"]]
        if cmd["cost"] == "wear":
            obj = _promote_source(state, key, prop, "floor")
    elif placement_kind := _scene_source(world, state, key, material, action):
        if cmd["cost"] == "sample":
            return None
        if placement_kind == "scenery" or cmd["cost"] == "consume":
            raise ValueError("You need to establish where that object is before altering it.")
        prop = Prop(name=key.replace("_", " "), material=material).model_dump()
        if not ordinary_find(key, prop):
            raise ValueError("That isn't an ordinary item you can alter.")
        return _promote_source(state, key, prop, placement_kind)
    else:
        raise ValueError("You can't find that source here.")
    if "unknown" not in facts and not any(_supports(material, text) for text in facts):
        raise ValueError("You can't get that material from this source.")
    return obj


def _equipment(state, world, key, capability=None, pattern=None):
    if not key or key not in state["inventory"] or state["item_owners"].get(key) != "player":
        raise ValueError("You aren't carrying the required equipment.")
    obj = state["objects"].get(key, {})
    label = obj.get("name") or world["items"].get(key, key.replace("_", " "))
    if capability and capability not in world.get("item_uses", {}).get(key, ()) and not (
            pattern and obj.get("source") != "extraction" and pattern.search(label.casefold())):
        raise ValueError("That item isn't suited to this task.")


def extract(state, command, world, action):
    """Run inside the normal provisional batch. Only a committed turn persists the yield."""
    source, material = command["source"], command["material"].casefold()
    name = command["name"]
    key = item_key(name)
    prop = Prop(name=name, material=material).model_dump()
    named_materials = KNOWN_MATERIALS.intersection(key.split("_"))
    if (not ordinary_find(key, prop) or not eligible(name, world, state, derived_from=source)
            or (named_materials and not _supports(material, name))
            or key in world.get("_props", {}) or key == source or material == "unknown"):
        raise ValueError("You can't collect that as a new ordinary item.")
    cutting = CUT.search(action)
    if command["cost"] == "sample" and (cutting or TEAR.search(action)) and source != "player":
        command["cost"] = "wear"
    cost = command["cost"]
    obj = _source(state, world, dict(command, material=material), action)
    family = material_family(material)
    liquid = command["liquid"] or bool(LIQUIDS.intersection(material.split()))
    tool, vessel = command["tool"], command["container"]
    if source in (tool, vessel):
        raise ValueError("You need separate equipment to collect that.")
    if family in HARD:
        _equipment(state, world, tool, "chip")
    elif cutting:
        _equipment(state, world, tool, "cut", SHARP)
    elif tool:
        _equipment(state, world, tool)
    if liquid or vessel:
        _equipment(state, world, vessel, "contain_liquid", VESSEL)
    for other in state["objects"].values():
        props = other.get("properties", {})
        if props.get("extracted_from") == source and other["material"] == family and cost == "sample":
            raise ValueError("You have already gathered that material from this source.")
        if vessel and props.get("container") == vessel and other["condition"] == "intact":
            raise ValueError("That container is already in use.")

    if cost != "sample" and not obj:
        raise ValueError("You cannot alter that source this way.")
    if obj and obj.get("properties", {}).get("extracted_from") and cost != "consume":
        raise ValueError("That small sample would have to be used up.")
    if cost == "consume":
        if source not in state["inventory"]:
            raise ValueError("You must be carrying the source to use it up.")
        assign_item(state, source, "consumed")
        del state["objects"][source]
    elif cost == "wear":
        props = obj.setdefault("properties", {})
        condition = props.get("wear", props.get("initial_condition", "sound"))
        if condition == "fragile":
            raise ValueError("There is too little left to remove another piece safely.")
        props["wear"] = "fragile" if condition == "worn" else "worn"

    result = prop_record(key, prop, state, "extraction")
    result["properties"]["extracted_from"] = source
    if vessel:
        result["properties"]["container"] = vessel
    state["objects"][key] = result
    assign_item(state, key, "player")
    return f"You collect {name}." + {"wear": " The source shows wear.",
                                     "consume": " The source is used up."}.get(cost, "")
