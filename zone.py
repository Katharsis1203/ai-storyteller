"""Local routes, mechanism requirements and bounded decisions by present actors."""
import re
from actors import able, health, condition
from relationships import placement
from identity import acquainted
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class SceneCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["move","interact"]
    target: str = Field(min_length=1,max_length=60)
    tool: str | None = Field(default=None,min_length=1,max_length=80)


class SocialCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["social"]
    actor: str = Field(min_length=1,max_length=80)
    attitude: Literal["unchanged","hostile","calm"] = "unchanged"
    response: Literal["express","introduce","speak","refuse","permit","assist","strike"] = "express"
    player_intent: str | None = Field(default=None,min_length=1,max_length=250)
    intent: str | None = Field(default=None,min_length=1,max_length=250)
    discretionary: str | None = Field(default=None,min_length=1,max_length=400)
    subject: str | None = Field(default=None,min_length=1,max_length=100)
    tool: str | None = Field(default=None,max_length=80)
    reason: str | None = Field(default=None,min_length=1,max_length=220)


def config(world, here):
    return world.get("_zone",{}).get("rooms",{}).get(here,{})


def actors(world, state):
    for npc in world.get("npcs",[]):
        key = npc["id"]
        location = state.get("actor_locations",{}).get(key,npc["location"])
        if location==state["location"] and npc.get("agency"):
            yield npc


def present(world, state, actor):
    npc = next((n for n in actors(world,state) if n["id"]==actor),None)
    if not npc:
        raise ValueError("Nobody there can respond.")
    return npc


def equipped(npc,state):
    return {key:v for key,v in npc["agency"].get("equipment",{}).items()
            if state["item_owners"].get(key,npc["id"])==npc["id"]}


def profile(npc,state):
    a, flags = npc["agency"],state["flags"]
    result = {k:npc[k] for k in ("id","name","personality","goal") if k in npc}
    result.update(hostile=bool(flags.get(a["hostility"])), equipment=list(equipped(npc,state)))
    result["within_reach"]=a.get("within_reach",True)
    result["acquainted"] = acquainted(npc,state)
    result["able"] = able(npc, state)
    result["condition"] = condition(health(npc, state))
    if a.get("status") and result["able"]:
        result["status"]=a["status"]
    if a.get("permission"):
        result.update(controls=a["controls"],permission=bool(flags.get(a["permission"])))
    result["confined"]=bool(a.get("released") and not flags.get(a["released"]))
    if a.get("capability"):
        result.update(capability=a["capability"],
                      helping=bool(flags.get(a["agreement"])))
    return result


def eligible(state, spec):
    requirement = spec.get("requires_relationship")
    return not requirement or state.get("relationships", {}).get(requirement["target"]) == requirement["value"]


def shortcuts(state, world):
    room = config(world, state["location"])
    return [s for s in room.get("shortcuts", [])
            if eligible(state, room["mechanisms"][s["mechanism"]])]


def passable(flags, barrier):
    return not barrier or flags.get(barrier["flag"]) or flags.get(barrier.get("alternate"))


def options(state, world):
    mechanisms = config(world,state["location"]).get("mechanisms",{})
    return {key:spec["name"] for key,spec in mechanisms.items()
            if eligible(state, spec) and (spec.get("repeatable") or not state["flags"].get(spec["flag"]))}


def parse(text,state,world,demo):
    here = state["location"]
    if "_zone" not in world:
        return
    here_config = config(world,here)
    text = re.sub(r"^i +","",text.casefold().strip().rstrip(".!?"))
    for key,spec in here_config.get("mechanisms",{}).items():
        if text in (s.casefold() for s in spec.get("aliases",[])):
            return dict(type="interact",target=key)
    exits = world["locations"][here]["exits"]
    if len(exits)==1 and text in here_config.get("leave",[]):
        return dict(type="move",target=exits[0])
    match = re.fullmatch(r"(?:go|walk|move|head|enter|return|travel|climb)(?: back)?(?: to| into| through)?(?: the)? (.+)",text)
    if match:
        for key in exits:
            if match[1] in (key,*world["_zone"].get("aliases",{}).get(key,[])):
                return dict(type="move",target=key)
    if demo:
        return demo_response(text,state,world)


def demo_response(text,state,world):
    """Offline grammar only. Live encounters always go through interpretation."""
    candidates=list(actors(world,state))
    for npc in candidates:
        a = npc["agency"]
        aliases = "|".join(re.escape(s) for s in [npc["id"],*a.get("names",[])])
        if len(candidates)>1 and not re.search(r"\b(?:"+aliases+r")\b",text):
            continue
        reply = dict(type="social",actor=npc["id"],response="speak",reason="Offline conversation.")
        if (re.fullmatch(r"ask (?:the )?(?:"+aliases+r") (?:for )?(?:their|his|her|your) name",text)
                or text in ("what is your name","what's your name","who are you")):
            return dict(reply, response="introduce")
        if re.fullmatch(r"(?:attack|punch|hit|strike) (?:the )?(?:"+aliases+r")",text):
            return dict(type="apply_force",target=npc["id"],method="strike")
        if re.fullmatch(r"(?:threaten|fight) (?:the )?(?:"+aliases+r")",text):
            return dict(reply,attitude="hostile",response="refuse")
        if text in ("back down","lower my hands","surrender","apologize","apologise"):
            return dict(reply,attitude="calm")
        if re.fullmatch(r"show (?:the )?(?:(?:"+aliases+r") (?:the )?)?(?:flood )?order",text):
            if state["flags"].get(a.get("evidence")) and a.get("permission"):
                reply.update(response="permit", subject=a["controls"])
            return reply
        if re.fullmatch(r"ask (?:the )?(?:"+aliases+r") (?:for help|to help|to help me|for the key)",text):
            if a.get("agreement") and a.get("capability") and not profile(npc,state)["confined"]:
                reply.update(response="assist", subject=a["capability"])
            return reply
        if re.fullmatch(r"(?:talk|speak) to (?:the )?(?:"+aliases+r")",text):
            return reply


def description(state, world):
    here,flags = state["location"],state["flags"]
    text = world["locations"][here]["description"]
    for detail in config(world,here).get("descriptions",[]):
        if flags.get(detail["when"]):
            text=detail["replace"] if "replace" in detail else text+" "+detail["text"]
    for npc in actors(world,state):
        a = npc["agency"]
        view = profile(npc,state)
        if view["condition"] != "conscious":
            text += f" {npc['name']} is {view['condition']}."
            continue
        text += " "+(a["confined"] if view.get("confined") else a.get("presence",npc["name"]+" is here."))
        if view["equipment"]:
            text += " "+npc["name"]+" carries a "+", ".join(gear["name"] for gear in equipped(npc,state).values())+"."
        if view["hostile"]:
            text += " "+npc["name"]+" watches you with open hostility."
        elif view.get("permission"):
            text += " You have permission to take the "+world["items"][a["controls"]]+"."
        elif view.get("helping"):
            text += " "+npc["name"]+" is ready to help."
    for key,feature in world.get("features",{}).items():
        if feature.get("portable") and feature.get("location")==here and key not in state["item_owners"]:
            text += " "+feature["condition"]
    return text


def check_access(state,world,spec,item=None):
    if not spec.get("guard"):
        return
    guard=present(world,state,spec["guard"])
    if not able(guard, state):
        return
    view=profile(guard,state)
    if view["hostile"] or (item is not None and (
            not view.get("permission") or view.get("controls") != item)):
        raise ValueError(guard["name"]+" blocks your reach.")


def scope_response(command, world, evidence):
    """An ungrounded mechanical suggestion falls back to an ordinary exchange."""
    kind = command["response"]
    if kind not in ("permit", "assist", "refuse"):
        return command
    if kind == "refuse" and not command.get("subject"):
        return command
    npc = next((n for n in world.get("npcs", []) if n["id"] == command["actor"]), None)
    if not npc:
        return command
    agency = npc.get("agency", {})
    item_request = kind == "permit" or (kind == "refuse" and command["subject"] == agency.get("controls"))
    subject = agency.get("controls" if item_request else "capability")
    if subject and subject == command.get("subject"):
        names = [subject.replace("_", " "), *agency.get("topics", {}).get(subject, [])]
        if item_request:
            names.extend(world.get("features", {}).get(subject, {}).get("pickup_names", []))
            names.append(world.get("items", {}).get(subject, subject))
        if any(re.search(r"\b" + re.escape(name) + r"\b", evidence, re.I) for name in names):
            return command
    if kind == "refuse":
        return dict(command, subject=None)
    # The private reason may contain unrevealed motives. Never copy it into prose.
    return dict(command, response="express", attitude="unchanged", subject=None, tool=None)


def social(state,command,world):
    npc=present(world,state,command["actor"])
    a,flags=npc["agency"],state["flags"]
    response=command["response"]
    name=npc["name"]
    if not able(npc, state):
        raise ValueError(name+" cannot respond right now.")
    if response in ("express", "introduce"):
        if command["tool"] or command["subject"]:
            raise ValueError("The exchange goes no further. Nothing changes hands.")
        if response == "introduce":
            if command["attitude"] != "unchanged":
                raise ValueError("The introduction trails off.")
            state.setdefault("npc_state", {}).setdefault(npc["id"], {})["acquainted"] = True
            return f'"My name is {name}."'
        if command["attitude"] == "unchanged":
            return name + " reacts to you."
    if command["attitude"]!="unchanged":
        flags[a["hostility"]]=command["attitude"]=="hostile"
    hostile=flags.get(a["hostility"])
    if hostile:
        for field in ("permission","agreement"):
            if a.get(field):
                flags[a[field]]=False
    if response == "express":
        return name + (" bristles at you." if hostile else " relaxes a little.")
    if response=="strike":
        tool=equipped(npc,state).get(command["tool"])
        if (not hostile or not tool or not tool.get("impact") or profile(npc,state).get("confined")
                or not a.get("within_reach",True)):
            raise ValueError("No valid hostile strike is possible with that equipment.")
        return name+" strikes you with a "+tool["name"]+"."
    if command["tool"]:
        raise ValueError("No weapon is being used.")
    if response=="permit":
        if (hostile or not a.get("permission") or a.get("controls") not in world.get("items",{})
                or command["subject"] != a["controls"]):
            raise ValueError("Permission was not granted.")
        flags[a["permission"]]=True
        return name+" grants access to the "+world["items"][a["controls"]]+"."
    if response=="assist":
        if (hostile or not a.get("agreement") or profile(npc,state).get("confined")
                or not a.get("capability") or command["subject"] != a["capability"]):
            raise ValueError(name+" cannot offer that help.")
        destination=a.get("destination",state["location"])
        if destination!=state["location"]:
            if destination not in world["locations"][state["location"]]["exits"]:
                raise ValueError("The helper cannot reach that place.")
            barrier=config(world,state["location"]).get("barriers",{}).get(destination)
            if not passable(flags, barrier):
                raise ValueError(barrier["blocked"])
            state.setdefault("actor_locations",{})[npc["id"]]=destination
        flags[a["agreement"]]=True
        return name+" agrees to help at the "+destination.replace("_"," ")+"."
    if response=="refuse":
        for field, subject in (("permission","controls"), ("agreement","capability")):
            if command["subject"] and command["subject"] == a.get(subject) and flags.get(a.get(field)):
                flags[a[field]]=False
        return name+" declines the current request."
    return name+" responds without taking physical action."


def resolve(state,command,world):
    here,flags=state["location"],state["flags"]
    if "_zone" not in world:
        raise ValueError("No local interaction is available.")
    if command["type"]=="social":
        return social(state,command,world)
    local=config(world,here)
    key=command["target"]
    if command["type"]=="move":
        if command.get("tool"):
            raise ValueError("Use a tool on the obstacle before moving.")
        if key not in world["locations"][here]["exits"]:
            raise ValueError("There is no direct way there from here.")
        barrier=local.get("barriers",{}).get(key)
        if not passable(flags, barrier):
            raise ValueError(barrier["blocked"])
        state["location"]=key
        return "You step into the "+key.replace("_"," ")+"."
    spec=local.get("mechanisms",{}).get(key)
    if not spec:
        raise ValueError("That mechanism is out of reach.")
    check_access(state,world,spec)
    if not eligible(state, spec):
        raise ValueError(spec["missing"])
    if flags.get(spec["flag"]) and not spec.get("repeatable"):
        return spec.get("already", "It is already open.")
    if blocker := spec.get("blocked_by_relationship"):
        link = placement(state, world, blocker["object"])
        if link.get(blocker["relation"]) == blocker["target"]:
            raise ValueError(spec["missing"])
    if spec.get("requires") and not flags.get(spec["requires"]):
        raise ValueError(spec["missing"])
    if command.get("tool") and not spec.get("capability"):
        raise ValueError("That tool has no established use here.")
    prefix=""
    capability=spec.get("capability")
    if capability:
        selected=command.get("tool")
        suitable=[i for i in state["inventory"] if capability in world.get("item_uses",{}).get(i,[])]
        helper=next((n for n in actors(world,state) if able(n,state) and n["agency"].get("capability")==capability
                     and flags.get(n["agency"]["agreement"]) and not flags.get(n["agency"]["hostility"])),None)
        if selected and selected not in suitable:
            raise ValueError(spec["blocked"])
        support = spec.get("support")
        if not selected and support and flags.get(support["when"]):
            prefix = support["text"] + " "
        elif helper and not selected:
            prefix=helper["name"]+" lends a hand. "
        elif suitable:
            prefix="You use the "+world["items"].get(selected or suitable[0],selected or suitable[0])+". "
        else:
            raise ValueError(spec["blocked"])
    flags[spec["flag"]]=True
    return prefix+spec["success"]


def local_flags(state,world):
    """Keep location requirements and local actor state. Preserve false values."""
    here = state["location"]
    local = config(world,here)
    keys = set()
    for gate in local.get("barriers",{}).values():
        keys.update((gate["flag"],gate.get("alternate")))
    for mechanism in local.get("mechanisms",{}).values():
        keys.update((mechanism["flag"],mechanism.get("requires"),mechanism.get("support",{}).get("when")))
    for detail in local.get("descriptions",[]):
        keys.add(detail["when"])
    for npc in actors(world,state):
        keys.update(npc["agency"].get(field) for field in (
            "hostility","permission","agreement","released","evidence"))
    return {k:v for k,v in state["flags"].items() if k in keys}


def surroundings(state,known,world):
    """Only observed features and local public facts, never solution verbs."""
    if "_zone" not in world:
        return []
    here=state["location"]
    notes=[world["locations"][here]["description"]]
    for key in sorted(known):
        feature=world.get("features",{}).get(key,{})
        if state["flags"].get("unlocked:" + key):
            feature = {**feature, **feature.get("unlocked", {})}
        origin=feature.get("attachment",{}).get("location",feature.get("location"))
        if origin!=here or "touch" not in feature:
            continue
        if key in state["item_owners"] and "attachment" in feature:
            owner=state["item_owners"].get(key)
            if owner == "floor" and state.get("floor_locations", {}).get(key) == here:
                notes.append(feature.get("floor", {}).get("touch", f"The {key.replace('_',' ')} is on the floor."))
            else:
                if feature.get("after_pickup"):
                    notes.append(feature["after_pickup"])
        else:
            notes.append(feature["touch"])
    return notes
