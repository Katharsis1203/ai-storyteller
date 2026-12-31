"""Deterministic first pass at overcoming a fixture's attachment."""
import re
import actors
import zone
from model_input import OptionalEntries
from relationships import assign_item, place_on_floor
from modifiers import review_force
from objects import break_object, described_surface, material_family
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Circumstance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["cloth_grip", "leverage"]
    evidence: str = Field(min_length=1, max_length=500)
    item: str | None = Field(default=None, max_length=100)


class SurfaceHint(BaseModel):
    """An interpreter comparison with a quoted description, never a state patch."""
    model_config = ConfigDict(extra="forbid", strict=True)
    quote: str = Field(min_length=3, max_length=180)
    material: Literal["wood","masonry","iron","stone","ceramic","glass"]


class ForceCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["apply_force"]
    target: str = Field(min_length=1, max_length=100)
    method: Literal["pull", "push", "bend", "strike", "charge"]
    tool: str | None = Field(default=None, max_length=100)
    surface_hint: SurfaceHint | None = None
    effort: Literal["normal","maximum"] = "normal"
    discretionary: OptionalEntries[Circumstance] = Field(default_factory=list, max_length=6)


RESISTANCE = {"ceramic": 2, "glass": 1, "wood": 3, "brick": 4, "iron": 6, "stone": 7}
WEAKNESS = {"sound": 0, "loose": 2, "severely_corroded": 3, "partly_withdrawn": 4}
EFFORT = {"pull": 2, "push": 2, "bend": 2, "strike": 2, "charge": 3}
THROW_FORCE = {"normal": 2, "maximum": 3}


def surface_profile(command, world, state):
    """Return a temporary resistance profile. Never override a registered fixture."""
    target = command["target"]
    surface = world.get("features", {}).get(target, {}).get("surface")
    if surface in RESISTANCE:
        return surface, "fixed surface"
    if target in world.get("features", {}) or target in world.get("items", {}):
        return None
    location = world.get("locations", {}).get(state["location"], {})
    material = location.get("hard_surfaces", {}).get(target)
    if material:
        return (material, "location") if material in RESISTANCE else None
    record=state.get("objects",{}).get(target)
    if record:
        if record["location"]!=state["location"] or record["condition"]!="intact":
            return None
        family = material_family(record["material"])
        return (family, "saved object") if family in RESISTANCE else None
    return described_surface(command,world,state)


def features_for(world, state):
    features = {}
    for key, feature in world.get("features", {}).items():
        if state["flags"].get("unlocked:" + key):
            feature = {**feature, **feature.get("unlocked", {})}
        attachment = feature.get("attachment")
        if attachment and attachment["location"] != state["location"]:
            continue
        if attachment and key in state["item_owners"]:
            name = world.get("items", {}).get(key, key.replace("_", " "))
            feature = feature.get("floor", feature.get("detached", {"condition":f"The {name} lies on the floor."}))
            if state.get("floor_locations", {}).get(key, state["location"]) != state["location"]:
                continue
            if key in state["inventory"]:
                feature = {"condition":f"The player carries the {world['items'][key]}. It is no longer on the floor.",
                           "touch":world["features"][key].get("after_pickup", "")}
            feature = {**feature, "pickup_names": world["features"][key].get("pickup_names", [])}
        features[key] = feature
    return features


def _break_on_contact(state, item, target_material, force):
    """The same tool can make contact while held or in flight."""
    obj = state["objects"].get(item)
    if not obj or target_material not in RESISTANCE:
        return ""
    family = material_family(obj["material"])
    if (family in RESISTANCE and RESISTANCE[target_material] > RESISTANCE[family]
            and force >= RESISTANCE[family]):
        return " " + break_object(state, item, family, obj["source"])
    return ""


def resolve_force(state, command, world, *, inherited_force=None, modifiers=(), action=""):
    projectile = inherited_force is not None
    target, method = command["target"], command["method"]
    feature = features_for(world, state).get(target, {})
    fixture = feature.get("attachment")
    tool = command.get("tool")
    if projectile:
        if state["item_owners"].get(tool)!="in_flight":
            raise ValueError("The projectile was not released.")
    elif tool and (tool not in state["inventory"] or state["item_owners"].get(tool) != "player"):
        raise ValueError("You are not carrying the proposed tool.")
    actor = next((n for n in zone.actors(world, state) if n["id"] == target), None)
    if actor:
        review = None if projectile else review_force(command, EFFORT[method], state, world, modifiers, action)
        score = inherited_force if projectile else review["final"]
        message, assessment = actors.impact(actor, state, command, score, projectile)
        if review and review["checks"]:
            assessment["force_review"] = review
        return message, assessment
    profile = surface_profile(command, world, state)
    if profile:
        if profile[0] not in RESISTANCE:
            raise ValueError("You cannot judge how much force that material will withstand.")
        fixture = {"material":profile[0], "condition":"sound", "methods":EFFORT}
    if not fixture or method not in fixture["methods"]:
        raise ValueError("You find nothing there that you can move that way.")
    threshold = max(1, RESISTANCE[fixture["material"]] - WEAKNESS[fixture["condition"]])
    prop = world.get("_props",{}).get(target)
    if profile and profile[1]=="saved object":
        props = state["objects"][target].get("properties",{})
        prop = dict(size=props.get("size","small"),condition=props.get("wear",props.get("initial_condition","sound")))
    if profile and prop:
        threshold = max(1,threshold + int(prop["size"]=="large")
                        - {"worn":1,"fragile":2}.get(prop["condition"],0))
    bonus = 0
    notes = []
    for entry in command["discretionary"]:
        kind, item, quote = entry["kind"], entry["item"], entry["evidence"]
        label = kind.replace("_", " ")
        if bonus:
            reason = "one advantage already counted"
        elif re.search(r"\b(no|not|without|never|might|if|don't|can't)\b", quote, re.I):
            reason = "preparation uncertain"
        elif item not in state["inventory"] or state["item_owners"].get(item) != "player":
            reason = "required item unavailable"
        elif kind not in world.get("item_uses", {}).get(item, []) or method not in {"pull","bend"}:
            reason = "unsuitable item or method"
        elif not re.search({"cloth_grip":r"\b(wrap\w*|bind\w*|wind\w*|grip\w*)\b",
                            "leverage":r"\b(lever\w*|pry\w*|wedg\w*)\b"}[kind],quote,re.I):
            reason = "use of item not established"
        else:
            reason = ""
        if not reason:
            bonus = 1
        notes.append(f"{label}: {reason or 'accepted (+1)'}")
    if projectile:
        score = inherited_force
        notes.append(f"Inherited throw force {score}")
    else:
        score = EFFORT[method] + bonus
        if profile and method=="strike" and (tool or command.get("effort")=="maximum"):
            score += 1
    review = None
    if not projectile:
        review = review_force(command, score, state, world, modifiers, action,
                              boosted=score > EFFORT[method])
        score = review["final"]
    if tool and tool==target:
        raise ValueError("An object cannot strike itself.")
    if profile:
        material,source = profile
        notes.append(f"{material} resistance from {source}")
        name = target.replace("_"," ")
        if score>=threshold and source in ("recent narration","scene","saved object","soft object") and method in {"charge","strike","bend"}:
            result=break_object(state,target,material,source,world)
        else:
            result=f"The {name} holds firm. No lasting damage."
        if not projectile and method == "strike" and tool:
            result += _break_on_contact(state, tool, material, score)
    elif score >= threshold:
        place_on_floor(state, target)
        result = fixture.get("on_detach") or feature.get("detached", {}).get("condition") or (
            f"The {target.replace('_', ' ')} comes free and falls to the floor.")
    else:
        result = fixture["resists"]
    return result, {**({"force_review":review} if review and review["checks"] else {}), "force": score, "resistance": threshold, "circumstances": notes,
                    "material":fixture["material"], "source":profile[1] if profile else "fixture"}


class ThrowCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["throw"]
    effort: Literal["normal","maximum"] = "normal"
    item: str = Field(min_length=1,max_length=100)
    target: str | None = Field(default=None,min_length=1,max_length=100)
    surface_hint: SurfaceHint | None = None


def resolve_throw(state, command, world, chain, contact, force):
    item=command["item"]
    def release(node):
        if item not in state["inventory"] or state["item_owners"].get(item)!="player":
            raise ValueError("You are not holding that object.")
        assign_item(state, item, "in_flight")
        node["message"]=f"Released {item.replace('_',' ')}."
    chain.run({"type":"release","item":item},release)
    chain.publish(force=force)
    impact=None
    result=""
    if command["target"]:
        strike=ForceCommand(type="apply_force", method="strike", tool=item,
                            target=command["target"], surface_hint=command["surface_hint"])
        request=strike.model_dump()
        def collide(node):
            message,assessment=resolve_force(state,request,world,inherited_force=chain.inherit("force"))
            node.update(message=message,assessment=assessment)
            def check_projectile(child):
                damage = _break_on_contact(state, item, assessment.get("material"), chain.inherit("force"))
                child["message"] = damage.strip() or "Projectile remains intact."
                return damage
            message+=chain.run({"type":"projectile_damage","item":item},check_projectile)
            contact()
            return message,assessment
        result,impact=chain.run(request,collide)
    if state["item_owners"].get(item)=="in_flight":
        def land(node):
            place_on_floor(state, item)
            name=world["items"].get(item,state["objects"].get(item,{}).get("name",item))
            node["message"]=f"The {name.lower()} lands on the floor."
            return node["message"]
        result+=" "+chain.run({"type":"relocate","item":item,"destination":"floor"},land)
    return result.strip(),impact
