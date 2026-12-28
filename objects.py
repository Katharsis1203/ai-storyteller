"""Ground ordinary objects in local descriptions and persist only meaningful changes."""
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_serializer


class ObjectRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    material: Literal["iron","wood","brick","stone"]
    location: str
    condition: Literal["intact","broken"]
    source: str
    properties: dict[str,str] = Field(default_factory=dict)
    integrity: int | None = Field(default=None, ge=0, le=100)
    discretionary: list[str] = Field(default_factory=list)

    @model_serializer(mode="wrap")
    def serialize_record(self, handler):
        data = handler(self)
        if self.integrity is None:
            data.pop("integrity", None)
        if not self.discretionary:
            data.pop("discretionary", None)
        if not self.properties:
            data.pop("properties", None)
        return data


# Common props only. Doors, architecture, valuables and quest items require author rules.
PORTABLE = {"stool","chair","mug","cup","bowl","plank","stick","peg","spoon",
            "bucket","crate","shard","rod","block","pebble"}
BREAKABLE = PORTABLE | {"table","bench","shelf","fence"}
MATERIAL_WORDS = {
    "wood": ("wood", "wooden", "timber", "oak", "pine"),
    "masonry": ("masonry", "brick", "brickwork"),
    "iron": ("iron", "metal", "metallic", "steel"),
    "stone": ("stone", "granite", "slate", "rock"),
}
EXCLUDED = re.compile(r"\b(no|not|never|without|imagined?|absent|gone|missing|if|might|could|would|"
                      r"remember\w*|dream\w*|wish\w*|pretend\w*|recall\w*|once|yesterday|"
                      r"broken|shattered|destroyed|enchanted|magical|legendary|locked|bolted)\b|n't|n’t",re.I)


def player_first_mentions(messages):
    """A repeated player claim cannot serve as independent evidence of a prop."""
    first = {}
    for message in messages:
        for word in re.findall(r"[a-z]+",message["content"].casefold()):
            noun=word.removesuffix("s")
            if noun in BREAKABLE:
                first.setdefault(noun,message["role"])
    return {key for key,role in first.items() if role=="user"}


def described_surface(command, world, state):
    target = command["target"]
    if not re.fullmatch("[a-z]{2,32}",target):
        return None
    location = world["locations"][state["location"]]
    hint = command.get("surface_hint")
    sources = [("scene", location.get("description","")), ("scene",world.get("layout",""))]
    sources.extend(("recent narration",text) for text in reversed(world.get("_recent_narration",[])))
    for source,text in sources:
        if source=="recent narration" and target in world.get("_player_introduced",()):
            continue
        if source=="recent narration" and target in BREAKABLE and not location.get("allow_loose_props",True):
            continue
        for sentence in re.split(r"[.!?\n]",text.casefold()):
            if EXCLUDED.search(sentence) or '"' in sentence or '“' in sentence or re.search(r"\b(?:claims?|says?|asks?|mentions?|describes?|suppos\w*|in the past)\b",sentence):
                continue
            for family,words in MATERIAL_WORDS.items():
                match=re.search(r"\b(?:"+"|".join(words)+r")\s+"+target+r"s?\b",sentence)
                if not match:
                    continue
                if hint and (hint["material"]!=family or hint["quote"].casefold() not in sentence
                             or match[0] not in hint["quote"].casefold()):
                    return None
                return ("brick" if family=="masonry" else family), source
    return None


def promote(state, target, material, source, world=None):
    # Preserve identity details once, without freezing transient conditions.
    facts = (world or {}).get("_facts", {}).get(target, {})
    properties = {key:facts[key] for key in ("colour",) if key in facts}
    traits = {key:facts[key] for key in ("discretionary","integrity") if key in facts}
    return state["objects"].setdefault(target, {
        "name":f"{'Wooden' if material=='wood' else material.title()} {target}", "material":material, "location":state["location"],
        "condition":"intact", "source":source, **traits, **({"properties":properties} if properties else {})})


def break_object(state, target, material, source, world=None):
    record=promote(state,target,material,source,world)
    record["condition"]="broken"
    record["integrity"]=0
    state.get("floor_locations", {}).pop(target, None)
    if not state.get("floor_locations"):
        state.pop("floor_locations", None)
    state["item_owners"][target]="broken"
    if target in state["inventory"]:
        state["inventory"].remove(target)
    result=f"The {target} breaks."
    if material=="wood":
        part="leg" if target in {"stool","table","chair","bench"} else "splinter"
        key=f"{target}_{part}"
        if key in state["objects"] or key in state["item_owners"]:
            raise ValueError("That fragment is already accounted for.")
        state["objects"][key]={"name":f"Wooden {part} from the {target}", "material":"wood",
                               "location":state["location"],"condition":"intact","source":target,
                               "discretionary":[f"Broken off the {target.replace('_', ' ')}."]}
        state["item_owners"][key]="floor"
        result+=f" A wooden {part} falls to the floor."
    return result
