"""Authoritative game rules for validated requests."""
import copy
import re
from dataclasses import dataclass, field
from typing import Annotated, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator, model_serializer
import zone
import actors
from actors import INJURY_GUIDE
from relationships import transitions

from force import THROW_FORCE, ThrowCommand, resolve_throw, SurfaceHint, ForceCommand, resolve_force, surface_profile
from consequences import assess, reactions

from objects import Prop, eligible, prop_record, ObjectRecord, promote, recover_loose_item, placed, available_key, item_key, deliveries, ordinary_find, pickup_key

from modifiers import review_damage, review_force
from chains import RequestChain

RULES_VERSION = "relationship-guide-1"
CATALOG = {"meal": {"price": 2}, "beer": {"price": 1}}
INJURIES = {"stub_toe": 1, "paper_cut": 1, "hot_kettle": 5}
RECOVERY = {"healing_leaf": 2, "hearth_rest": 5}


class SimpleCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["wait", "observe", "take_letter", "read_letter", "accept_challenge", "stub_toe", "paper_cut", "hot_kettle", "hearth_rest", "use_leaf", "return_sword"]


class BuyCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["buy"]
    product: Literal["meal", "beer"]
    quantity: int = Field(ge=1, le=10)


class GiveCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["give"]
    source: str = Field(default="player",min_length=1,max_length=100)
    item: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=100)


class InjuryCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["injury"]
    cause: Literal["impact", "abrasion"]
    surface: Literal["floor", "wall", "door"]
    severity: Literal["trivial", "minor"]


class RepositionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["reposition"]
    target: str = Field(min_length=1,max_length=60)
    destination: str = Field(min_length=1,max_length=60)
    relation: Literal["on","beside","under"] = "on"


class PickupCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["pickup"]
    discovery: Prop | None = None
    target: str = Field(min_length=1, max_length=100)
    surface_hint: SurfaceHint | None = None


Command = Annotated[Union[zone.SceneCommand, zone.SocialCommand, SimpleCommand, BuyCommand, GiveCommand, InjuryCommand, ForceCommand, PickupCommand, RepositionCommand, ThrowCommand], Field(discriminator="type")]
COMMAND_ADAPTER = TypeAdapter(Command)


class NPCState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    acquainted: bool = False


class GameState(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    location: str
    silver: int = Field(ge=0, le=1_000_000)
    health: int = Field(ge=0)
    max_health: int = Field(ge=1)
    inventory: list[str]
    flags: dict[str, bool]
    item_owners: dict[str, str]
    objects: dict[str,ObjectRecord] = Field(default_factory=dict)
    relationships: dict[str, str] = Field(default_factory=dict)
    npc_state: dict[str, NPCState] = Field(default_factory=dict)
    actor_health: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)
    actor_locations: dict[str,str] = Field(default_factory=dict)
    floor_locations: dict[str,str] = Field(default_factory=dict)

    @model_serializer(mode="wrap")
    def snapshot(self, handler):
        data = handler(self)
        if not self.relationships:
            data.pop("relationships", None)
        if not self.npc_state:
            data.pop("npc_state", None)
        if not self.actor_health:
            data.pop("actor_health", None)
        if not self.actor_locations:
            data.pop('actor_locations',None)
        if not self.floor_locations:
            data.pop("floor_locations",None)
        return data

    @model_validator(mode="after")
    def valid_state(self):
        if self.health > self.max_health:
            raise ValueError("Health exceeds its maximum.")
        if any(self.item_owners.get(key) != "floor" for key in self.floor_locations):
            raise ValueError("Only loose objects can have floor locations.")
        if len(self.inventory) != len(set(self.inventory)):
            raise ValueError("Inventory has duplicate item IDs.")
        held = {item for item, owner in self.item_owners.items() if owner == "player"}
        if set(self.inventory) != held:
            raise ValueError("Inventory and recorded item ownership disagree.")
        for key,obj in self.objects.items():
            owner=self.item_owners.get(key)
            if not owner or (obj.condition=="broken") != (owner=="broken"):
                raise ValueError("Object condition and ownership disagree.")
        return self


@dataclass
class Resolution:
    state: dict
    outcomes: list
    events: list
    chains: list = field(default_factory=list)

    def __post_init__(self):
        for outcome in self.outcomes:
            outcome.setdefault("success", False if outcome["status"] == "blocked" else None)
            outcome.setdefault("changes", {})
            outcome.setdefault("relationships", [])
            outcome.setdefault("discretionary", outcome["message"])


def upgrade_state(state, history=()):
    state = copy.deepcopy(state)
    state.setdefault("max_health", 100)
    state.setdefault("health", state["max_health"])
    if "item_owners" not in state:
        owners = {"longsword": "unknown", "ring": "unknown", "letter": "messenger" if not state["flags"].get("challenge_delivered") else "unknown", "healing_leaf": "elara"}
        # Infer only explicit old transfers; otherwise keep absent ownership unknown.
        for record in history:
            changes = record["changes"]
            target = re.search(r"\bto\s+(senna|elara|messenger)\b", record["action"].lower())
            for item in changes.get("removed_items", []):
                owners[item] = target.group(1) if target else "unknown"
            for item in changes.get("added_items", []):
                owners[item] = "player"
        for item in state["inventory"]:
            owners[item] = "player"
        for item, owner in list(owners.items()):
            if owner == "player" and item not in state["inventory"]:
                owners[item] = "unknown"
        state["item_owners"] = owners
    return GameState.model_validate(state).model_dump()


def describe_changes(before, after):
    changes = {}
    for field in ("health", "silver", "location"):
        if before[field] != after[field]:
            changes[field] = {"before": before[field], "after": after[field]}
    for field, items in [("added_items", [i for i in after["inventory"] if i not in before["inventory"]]), ("removed_items", [i for i in before["inventory"] if i not in after["inventory"]])]:
        if items:
            changes[field] = items
    for field in ("flags", "item_owners", "objects","actor_locations","floor_locations","actor_health","npc_state","relationships"):
        old, new = before.get(field, {}), after.get(field, {})
        entries = {k: {"before": old.get(k), "after": new.get(k)}
                   for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k)}
        if entries:
            changes[field] = entries
    return changes


def parse_action(text):
    """A deliberately bounded grammar, shared by demo and live mode."""
    text = re.sub(r"\s+", " ", text.lower().strip()).rstrip(".!?")
    text = re.sub(r"^i\s+", "", text)
    aliases = {
        "wait": "wait", "just wait": "wait", "look around": "observe",
        "take the letter": "take_letter", "take letter": "take_letter", "open the message": "take_letter",
        "accept the challenge": "accept_challenge", "accept challenge": "accept_challenge",
        "read the letter": "read_letter", "read letter": "read_letter",
        "stub my toe": "stub_toe", "stub toe": "stub_toe", "get a paper cut": "paper_cut",
        "touch the hot kettle": "hot_kettle", "rest by the hearth": "hearth_rest",
        "use a healing leaf": "use_leaf", "use healing leaf": "use_leaf", "ask elara for healing": "use_leaf",
    }
    if text in aliases:
        return {"type": aliases[text]}
    if text.startswith("/"):
        parts = text[1:].split()
        if parts == ["wait"]: return {"type": "wait"}
        if parts == ["take", "letter"]: return {"type": "take_letter"}
        if parts == ["accept", "challenge"]: return {"type": "accept_challenge"}
        if parts == ["read", "letter"]: return {"type": "read_letter"}
        if parts == ["rest"]: return {"type": "hearth_rest"}
        if parts == ["heal", "leaf"]: return {"type": "use_leaf"}
        if len(parts) == 2 and parts[0] == "injury" and parts[1] in INJURIES: return {"type": parts[1]}
        if len(parts) in (2, 3) and parts[0] == "buy" and parts[1] in CATALOG:
            if len(parts) == 3 and not re.fullmatch(r"\d{1,2}", parts[2]): raise ValueError("Quantity must be an integer from 1 to 10.")
            return {"type": "buy", "product": parts[1], "quantity": int(parts[2]) if len(parts) == 3 else 1}
        if len(parts) == 3 and parts[0] == "give": return {"type": "give", "item": parts[1], "target": parts[2]}
        if parts == ["return", "longsword", "senna"]: return {"type": "return_sword"}
        raise ValueError("Unsupported command. Open Supported actions for the registered commands.")
    purchase = re.fullmatch(r"(?:buy|order|purchase) (?:(a|an|one|two|three|\d{1,2}) )?(meals?|beers?)", text)
    if purchase:
        if purchase.group(1) is None and purchase.group(2).endswith('s'):
            return None  # An unspecified plural quantity needs interpretation/clarification.
        amount = purchase.group(1) or "1"
        words = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}
        return {"type": "buy", "product": purchase.group(2).rstrip("s"), "quantity": words.get(amount, int(amount) if amount.isdigit() else 1)}
    transfer = re.fullmatch(r"(?:give|hand) (?:(?:my|the) )?(sword|longsword|ring|letter|healing_leaf) to (senna|elara|messenger)", text)
    if transfer:
        return {"type": "give", "item": "longsword" if transfer.group(1) == "sword" else transfer.group(1), "target": transfer.group(2)}
    # No substring activation: recalling or negating a purchase cannot spend money.
    return None


CELL_ACTIONS = ("wait", "observe", "stub_toe", "injury")


def apply_command(state, command, world, *, modifiers=(), action=""):
    kind = command["type"]
    if "_zone" in world and kind not in CELL_ACTIONS and kind not in {"apply_force","pickup","throw","move","interact","social","give","reposition"}:
        raise ValueError("That action is unavailable here.")
    def present(actor):
        return any(n["id"] == actor and n.get("location") == state["location"] for n in world["npcs"])
    def transfer(item, owner):
        state["item_owners"][item] = owner
        state["inventory"] = [i for i in state["inventory"] if i != item]
        if owner == "player":
            state["inventory"].append(item)
            state["objects"].get(item,{}).get("properties",{}).pop("position",None)
    if kind in {"wait", "observe"}: return "No tracked state changes."
    if state["health"] == 0: raise ValueError("You need help at zero health; this action cannot be performed.")
    if kind in ("move","interact","social"):
        return zone.resolve(state,command,world)
    if kind == "reposition":
        key, anchor = item_key(command["target"]), item_key(command["destination"])
        room = world["locations"][state["location"]]
        props = world.get("_props",{})
        anchors = {"floor", *room.get("hard_surfaces",{}), *props}
        anchors.update(k for k,o in state["objects"].items() if o["location"]==state["location"]
                       and state["item_owners"].get(k)=="floor")
        if not anchor or key == anchor or anchor not in anchors:
            raise ValueError("There is no suitable place there.")
        obj = state["objects"].get(key)
        if not obj and key in props and eligible(key,world,state):
            obj = prop_record(key,props[key],state,"soft object")
            state["objects"][key] = obj
        elif not obj or state["item_owners"].get(key) not in ("floor","player"):
            raise ValueError("That object is not free to move.")
        if obj["location"] != state["location"] or obj.get("properties",{}).get("size") in ("fixed","large"):
            raise ValueError("You cannot shift it that way.")
        position = command["relation"]+" the "+anchor.replace("_"," ")
        obj.setdefault("properties",{})["position"] = position
        transfer(key,"floor")
        state.setdefault("floor_locations",{})[key] = state["location"]
        return f"You put the {obj['name']} {position}."
    if kind == "pickup":
        target = command["target"]
        if target not in world["items"] and target not in world.get("features",{}):
            target = pickup_key(target,world,state)
            command["target"] = target
        feature=world.get("features",{}).get(target,{})
        if (feature.get("portable") and target not in state["item_owners"]
                and feature.get("location")==state["location"] and target in world["items"]):
            zone.check_access(state,world,feature,item=target)
            transfer(target,"player")
            return "You take the "+world["items"][target]+"."
        fixture = world.get("features", {}).get(target, {}).get("attachment", {})
        if target in state["inventory"]:
            raise ValueError("You are already carrying that item.")
        if target in world["items"] and state["item_owners"].get(target)=="floor" and state.get("floor_locations",{}).get(target,fixture.get("location",state["location"]))==state["location"]:
            transfer(target,"player")
            return f"You pick up the {world['items'][target].lower()}."
        if target in state["objects"]:
            obj=state["objects"][target]
            if obj["location"]!=state["location"] or obj["condition"]!="intact" or state["item_owners"].get(target)!="floor":
                raise ValueError("That object is no longer available.")
            transfer(target,"player")
            return f"You pick up the {obj['name'].lower()}."
        prop = world.get("_props",{}).get(target)
        if prop is None and command.get("discovery"):
            candidate = command["discovery"]
            if (ordinary_find(target,candidate) and re.search(r"\b(?:look for|search|find|seek|scour|rummage)\b",action,re.I)
                    and re.search(r"\b"+re.escape(target.replace("_"," "))+r"\b",action,re.I)
                    and not re.search(r"\b(?:conjure|summon|wish|pretend|imagine|magical|enchanted|master key)\b",action,re.I)):
                prop = candidate
        if prop and eligible(target,world,state):
            if prop["size"] not in ("small","medium"):
                raise ValueError("You cannot lift that away.")
            obj = prop_record(target,prop,state,"soft object")
            state["objects"][target] = obj
            transfer(target,"player")
            return f"You pick up the {obj['name']}."
        if eligible(target,world,state):
            profile=surface_profile(command,world,state)
            if profile and profile[1] in ("scene","recent narration"):
                obj=promote(state,target,*profile,world=world)
                transfer(target,"player")
                return f"You pick up the {obj['name'].lower()}."
        if obj := recover_loose_item(target,world,state):
            state["objects"][target] = obj
            transfer(target,"player")
            return f"You pick up the {obj['name']}."
        raise ValueError("There is no such loose item here to pick up.")
    if kind == "apply_force":
        return resolve_force(state, command, world, modifiers=modifiers, action=action)
    if kind == "injury":
        surfaces = world["locations"][state["location"]].get("hard_surfaces", {})
        surface = command["surface"]
        if surface not in surfaces or "injury" not in world.get("_zone",{}).get("guides",[]):
            raise ValueError("That impact surface is unavailable here.")
        severity = command["severity"]
        return f"{severity.capitalize()} {command['cause']} against the {surfaces[surface]} {surface}."
    if kind == "buy":
        quantity = command["quantity"]
        if not 1 <= quantity <= 10: raise ValueError("Quantity must be from 1 to 10.")
        cost = CATALOG[command["product"]]["price"] * quantity
        if state["silver"] < cost: raise ValueError("You do not have enough silver.")
        state["silver"] -= cost
        return f"Purchased and consumed {quantity} {command['product']}(s) for {cost} silver."
    if kind in INJURIES:
        if kind == "paper_cut" and "letter" not in state["inventory"]: raise ValueError("You need the letter before it can cause a paper cut.")
        return kind.replace('_',' ').capitalize()+"."
    if kind in {"use_leaf", "hearth_rest"}:
        if state["health"] == state["max_health"]: raise ValueError("You are already at full health; no recovery resource was consumed.")
        if kind == "use_leaf":
            owner = state["item_owners"].get("healing_leaf")
            if owner not in {"player", "elara"} or (owner == "elara" and not present("elara")):
                raise ValueError("No available healing leaf. The registered leaf is single-use.")
            transfer("healing_leaf", "consumed")
        amount = min(state["max_health"] - state["health"], RECOVERY["healing_leaf" if kind == "use_leaf" else "hearth_rest"])
        state["health"] += amount
        return f"Recovered {amount} health using {'the healing leaf' if kind == 'use_leaf' else 'hearth rest'}."
    if kind in {"take_letter", "accept_challenge"}:
        if not state["flags"]["challenge_delivered"]:
            if state["item_owners"].get("letter") != "messenger" or not present("messenger"): raise ValueError("The messenger cannot deliver that letter.")
            transfer("letter", "player")
            state["flags"]["challenge_delivered"] = True
        elif kind == "take_letter": raise ValueError("That letter has already been delivered.")
        if kind == "accept_challenge":
            if state["flags"]["challenge_accepted"]: raise ValueError("The challenge is already accepted.")
            state["flags"]["challenge_accepted"] = True
        return "Challenge accepted." if kind == "accept_challenge" else "The messenger handed you the sealed challenge."
    if kind == "read_letter":
        if "letter" not in state["inventory"]: raise ValueError("You do not hold the letter.")
        return "You read the letter; no tracked changes."
    if kind == "give":
        item, target = command["item"], command["target"]
        source = command.get("source","player")
        if source == target or target == "floor":
            raise ValueError("Choose a different recipient.")
        if source=="floor" and item in state["inventory"]:
            raise ValueError("That item is already held.")
        labels = {"player":"you","floor":"the ground"}
        for actor in (source,target):
            if actor in labels:
                continue
            if "_zone" in world:
                npc = zone.present(world,state,actor)
                if not actors.able(npc,state):
                    raise ValueError("They cannot exchange items right now.")
                labels[actor] = npc["name"]
            elif present(actor):
                labels[actor] = actor
            else:
                raise ValueError("The recipient is not a known NPC present here.")
        if source == "floor":
            if item not in world["items"] and item != item_key(item):
                raise ValueError("Use the local item identifier.")
            # Reuse pickup checks for location, portability, discovery and access.
            apply_command(state,dict(type="pickup",target=item),world)
            state.get("floor_locations",{}).pop(item,None)
        elif source != "player" and item not in state["objects"]:
            raise ValueError("That item requires its own release or access rules.")
        name = state["objects"].get(item,{}).get("name") or world["items"].get(item)
        if not name or state["item_owners"].get(item) != ("player" if source=="floor" else source):
            raise ValueError("You do not own that item." if source=="player" else "That item is unavailable.")
        transfer(item, target)
        if item in state["objects"]:
            state["objects"][item]["location"] = state["location"]
        if source=="floor":
            return f"You pick up the {name}." if target=="player" else f"{labels[target]} picks up the {name}."
        if source=="player":
            return f"You give the {name} to {labels[target]}."
        return f"{labels[source]} gives the {name} to {labels[target]}."
    if kind == "return_sword":
        if state["item_owners"].get("longsword") != "senna" or not present("senna"): raise ValueError("Senna does not hold the sword here.")
        transfer("longsword", "player")
        return "Senna returned your longsword under the tavern's return rule."
    raise ValueError("This action has no registered handler.")


def promote_items(resolution, proposals, narration, world):
    """Record narratively established props through the normal validated save/event path."""
    if not proposals or any(o["status"]=="blocked" for o in resolution.outcomes):
        return
    for item in proposals:
        before = resolution.state
        key = available_key(item.name,before,world)
        if not key or not eligible(item.name,world,before):
            continue
        owner = item.placement
        if owner=="npc":
            npc = next((n for n in zone.actors(world,before) if n["id"]==item.recipient),None)
            if not npc or not actors.able(npc,before):
                continue
            names = [npc["name"],npc.get("unknown_name",""),*npc["agency"].get("names",[])]
            if not any(key==item_key(gift) for label in names if label
                       for gift in deliveries(narration,label)):
                continue
            owner = npc["id"]
        elif item.recipient or not placed(item.name,narration,item.placement,explicit=True):
            continue
        if item.placement=="player":
            local = (n for n in world["npcs"] if before.get("actor_locations",{}).get(
                n["id"],n["location"])==before["location"])
            if not any(not n.get("agency") or actors.able(n,before) for n in local):
                continue
        state = copy.deepcopy(before)
        state["objects"][key] = dict(name=item.name,material=item.material.casefold(),source="narration",
                                     location=state["location"],condition="intact")
        state["item_owners"][key] = owner
        if owner == "player":
            state["inventory"].append(key)
        elif owner == "floor":
            state.setdefault("floor_locations",{})[key] = state["location"]
        resolution.state = GameState.model_validate(state).model_dump()
        cmd = dict(type="introduce_item",item=key)
        changes = describe_changes(before,resolution.state)
        message = f"Established {item.name} ({item.placement})."
        resolution.outcomes.append(dict(status="applied",command=cmd,success=True,message=message,
            changes=changes,relationships=transitions(before,resolution.state,world)))
        resolution.events.append(dict(command=cmd,before=before,after=copy.deepcopy(resolution.state),
                                      changes=changes,message=message,rules_version=RULES_VERSION))


def resolve_action(state, text, world):
    original = GameState.model_validate(state).model_dump()
    explicit = text.lstrip().startswith("/")
    fragments = [part.strip() for part in text.split(";")] if explicit else [text]
    if len(fragments) > 6:
        return Resolution(original, [{"status": "blocked", "message": "At most six commands are allowed in one turn."}], [])
    try:
        commands = []
        for fragment in fragments:
            if explicit and not fragment.startswith("/"): fragment = "/" + fragment
            command = parse_action(fragment)
            if command is None:
                return Resolution(original, [{"status": "flavor_only", "message": "No registered mechanical action matched. This text changes no backend values. Use Supported actions for hard changes."}], [])
            commands.append(command)
        return resolve_commands(original, commands, world)
    except ValueError as exc:
        return Resolution(original, [{"status": "blocked", "rejected": True, "message": f"No changes applied: {exc}"}], [])


def fulfill_social(chain, command, state, world):
    """Try the accepted effect on a copy. Failure preserves willingness and attitude."""
    actor = command["actor"]
    request = command["request"]
    item = item_key(request["item"])
    npc = zone.present(world,state,actor)
    trial = copy.deepcopy(state)
    owner = trial["item_owners"].get(item)
    source = "floor" if owner=="floor" or (not owner and item in world.get("_props",{})) else actor
    transfer = dict(type="give",item=item,source=source,target=request["target"])

    def attempt(node):
        profile = zone.profile(npc,trial)
        if profile["confined"] or not profile["within_reach"]:
            raise ValueError("The handover is out of reach.")
        if request["source"] and actors.resolve_name(request["source"],world,trial) not in (actor,source):
            raise ValueError("That is not theirs to give.")
        if not owner and source==actor:
            prop = request["discovery"]
            if not ordinary_find(item,prop) or not eligible(item,world,trial):
                raise ValueError("The requested item is unavailable.")
            trial["objects"][item] = prop_record(item,prop,trial,"social discovery")
            trial["item_owners"][item] = actor
        node["message"] = apply_command(trial,actors.canonical(transfer,world,trial),world)
        GameState.model_validate(trial)
        return node["message"]

    try:
        message = chain.run(transfer,attempt)
    except ValueError:
        return "unavailable", npc["name"]+" agrees to help, but cannot make the handover."
    state.update(trial)
    return "completed", message


def resolve_root(chain, command, state, before, world, proposed, modifiers, action):
    """Child effects share their parent's validation context and rollback boundary."""
    effects=[]
    review=None

    def consequences():
        nonlocal review
        effects.extend(assess(command, world, state, describe_changes(before,state), INJURY_GUIDE, proposed, before))
        hits=[e for e in effects if "damage" in e]
        primary=INJURIES.get(command["type"],0)
        if command["type"]=="injury":
            primary=INJURY_GUIDE[command["severity"]]["damage"]
        if len(hits)+bool(primary)>1:
            raise ValueError("Only one damage source per action is supported.")
        base=hits[0]["damage"] if hits else primary
        cause=hits[0]["kind"] if hits else command.get("cause",command["type"])
        review=review_damage(command,base,cause,before,world,modifiers,action)
        if base:
            def damage(node):
                amount=review["final"]
                state["health"]-=amount
                node["message"]=f"{amount} health lost."
                node["modifier_review"]=review
                if hits:
                    hits[0].update(damage=amount,message=f"{cause.capitalize()} against the {hits[0]['surface']} costs {amount} HP.")
                    node["message"]=hits[0]["message"]
            chain.run({"type":"damage","cause":cause,"base":base},damage)
        for effect in effects:
            if effect["status"]=="applied" and effect["kind"]=="noise":
                chain.run({"type":"noise"},lambda node: node.update(message=effect["message"]))

    def execute(node):
        if command["type"]=="throw":
            if state["health"]==0:
                raise ValueError("You need help at zero health.")
            effort = command["effort"]
            force_review = review_force(command, THROW_FORCE[effort], before, world,
                                        modifiers, action, boosted=effort=="maximum")
            message,assessment=resolve_throw(state,command,world,chain,consequences,force_review["final"])
            if force_review["checks"]:
                node["force_review"] = force_review
            if command["target"] is None:
                consequences()
        else:
            result=apply_command(state,command,world,modifiers=modifiers,action=action)
            if isinstance(result,zone.SceneEvents):
                node["events"] = result.events
                result = result.receipt()
            message,assessment=result if isinstance(result,tuple) else (result,None)
            if command["type"]=="social" and command.get("request"):
                node["fulfillment"],message = fulfill_social(chain,command,state,world)
            consequences()
        node["message"]=message if command["type"]!="throw" else "Threw "+command["item"].replace("_"," ")+"."
        if assessment and command["type"]!="throw":
            if "force_review" in assessment:
                node["force_review"]=assessment.pop("force_review")
            node["assessment"]=assessment
        if review["base"] and not any("damage" in e for e in effects):
            message+=f" {review['final']} health lost."
        for effect in effects:
            if effect["status"]=="applied":
                message+=" "+effect["message"]
        return message,assessment

    message,assessment=chain.run(command,execute)
    return message,assessment,effects,review


def resolve_commands(state, commands, world, proposals=None, modifiers=None, action=""):
    """Validate typed requests before executing an atomic batch on a copy."""
    original = GameState.model_validate(state).model_dump()
    new = copy.deepcopy(original)
    events, outcomes, seen = [], [], set()
    chain=RequestChain()
    if not commands:
        return Resolution(original, [{"status": "flavor_only", "message": "No new mechanical request was selected. Backend values are unchanged."}], [])
    if len(commands) > 6:
        return Resolution(original, [{"status": "blocked", "message": "At most six requests are allowed in one turn."}], [])
    try:
        injury_seen = False
        commands = [actors.canonical(COMMAND_ADAPTER.validate_python(c, strict=True).model_dump(), world, original) for c in commands]
        if any(c["type"]=="move" for c in commands[:-1]):
            raise ValueError("Finish moving before acting in the next room.")
        automatic = {(kind,rule["surface"]) for c in commands for kind,rule in reactions(c,world,state).items()
                     if kind in ("impact","abrasion") and not rule.get("requires_detachment")}
        # A separate impact suggestion for the same blow cannot override tool protection.
        automatic.update(("impact",c["target"]) for c in commands
                         if c["type"]=="apply_force" and c["method"]=="strike"
                         and c["tool"] and surface_profile(c,world,state))
        for index,command in enumerate(commands):
            previous=commands[index-1] if index else None
            if (previous and previous["type"]=="throw" and command["type"]=="apply_force"
                    and command["method"]=="strike" and command["tool"]==previous["item"]
                    and command["target"]==previous["target"]):
                continue  # The throw generates this contact itself.
            if command["type"] == "injury" and (command["cause"],command["surface"]) in automatic:
                continue  # The primary action already accounts for this injury.
            if contact := actors.contact_key(command, world):
                if contact in seen:
                    continue
                seen.add(contact)
            fingerprint = repr(sorted(command.items()))
            if fingerprint in seen: raise ValueError("Duplicate action in one batch. Use a purchase quantity instead of repeating it.")
            seen.add(fingerprint)
            before = copy.deepcopy(new)
            message,assessment,effects,review=resolve_root(
                chain,command,new,before,world,proposals[index] if proposals else [],
                modifiers[index] if modifiers else [],action)
            if command["type"]=="throw" and new["item_owners"].get(command["item"])=="floor":
                new.setdefault("floor_locations",{})[command["item"]]=new["location"]
            if command["type"]=="pickup":
                new.get("floor_locations",{}).pop(command["target"],None)
                if not new.get("floor_locations"):
                    new.pop("floor_locations",None)
            if command["type"]=="move":
                for item in new["inventory"]:
                    if item in new["objects"]:
                        new["objects"][item]["location"]=new["location"]
            if "_zone" in world and review["base"]:
                if injury_seen:
                    raise ValueError("Only one injury can be resolved at a time.")
                injury_seen=True
            if "in_flight" in new["item_owners"].values():
                raise ValueError("A projectile has no final location.")
            GameState.model_validate(new)
            changes = describe_changes(before, new)
            links = transitions(before, new, world)
            outcome = {"status": "applied", "command": command, "message": message,
                       "action_number":index+1, "changes":changes, "relationships":links,
                       "success": True, "discretionary":message}
            if "events" in chain.roots[-1]:
                outcome["events"] = chain.roots[-1]["events"]
            if "fulfillment" in chain.roots[-1]:
                outcome["fulfillment"] = chain.roots[-1]["fulfillment"]
            if assessment:
                # Contact can fail even while throwing, making noise or losing HP succeeds.
                target = command["target"]
                changed = any(edge["object"] == target for edge in links) or target in changes.get("objects", {})
                if assessment["source"] == "actor":
                    changed = assessment["damage"] > 0
                outcome["target_changed"] = changed
                if command["type"] == "apply_force":
                    outcome["success"] = changed
            if effects:
                outcome["consequences"] = effects
            if assessment:
                outcome["assessment"] = assessment
            if "force_review" in chain.roots[-1]:
                outcome["force_review"]=chain.roots[-1]["force_review"]
            outcome["modifier_review"]=review
            outcomes.append(outcome)
            events.append({"command": command, "before": before, "after": copy.deepcopy(new), "changes": changes, "message": message, "rules_version": RULES_VERSION})
            if effects:
                events[-1]["consequences"] = effects
            events[-1]["modifier_review"]=review
            events[-1]["chain"]=chain.roots[-1]
        return Resolution(new, outcomes, events, chain.roots)
    except ValueError as exc:
        return Resolution(original, [{"status": "blocked", "rejected": True, "message": f"No changes applied: {exc}"}], [], chain.roots)
