"""Authoritative game rules for validated requests."""
import copy
import re
from dataclasses import dataclass, field
from typing import Annotated, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator, model_serializer
import zone
import actors
from actors import INJURY_GUIDE
from relationships import assign_item, transitions

from force import THROW_FORCE, ThrowCommand, resolve_throw, SurfaceHint, ForceCommand, surface_profile
from consequences import assess, reactions
from extraction import ExtractCommand

from objects import (
    Prop, eligible, prop_record, ObjectRecord, placed, available_key, item_key,
    deliveries, ordinary_find,
)
from command_handlers import CATALOG, INJURIES, RECOVERY, CELL_ACTIONS, apply_command

from modifiers import review_damage, review_force
from chains import RequestChain

RULES_VERSION = "resolution-3"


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


Command = Annotated[Union[zone.SceneCommand, zone.SocialCommand, SimpleCommand, BuyCommand, GiveCommand, InjuryCommand, ForceCommand, PickupCommand, ExtractCommand, RepositionCommand, ThrowCommand], Field(discriminator="type")]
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

    @property
    def unresolved(self):
        return any(o.get("unresolved_effects") for o in self.outcomes)

    @property
    def extracted(self):
        # Exact personal collection shortcuts also produce an extraction record.
        return any((change["after"] or {}).get("source") == "extraction" and not change["before"]
                   for o in self.outcomes for change in o["changes"].get("objects", {}).values())

    def __post_init__(self):
        for outcome in self.outcomes:
            outcome.setdefault("success", False if outcome["status"] == "blocked" else None)
            outcome.setdefault("changes", {})
            outcome.setdefault("relationships", [])
            outcome.setdefault("discretionary", outcome["message"])

    def record(self, command, after, message, world, **details):
        """Advance the ledger by one validated snapshot. Never mutate a shared boundary."""
        before = self.state
        changes = describe_changes(before, after)
        links = transitions(before, after, world, changes)
        common = dict(command=command, message=message, changes=changes, **details)
        outcome = dict(status="applied", success=True, discretionary=message,
                       relationships=links, **common)
        event = dict(before=before, after=after, rules_version=RULES_VERSION, **common)
        self.outcomes.append(outcome)
        self.events.append(event)
        self.state = after
        return outcome, event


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
    if before["inventory"] != after["inventory"]:
        for field, source, other in (("added_items", after, before), ("removed_items", before, after)):
            existing = set(other["inventory"])
            items = [i for i in source["inventory"] if i not in existing]
            if items:
                changes[field] = items
    for field in ("flags", "item_owners", "objects","actor_locations","floor_locations","actor_health","npc_state","relationships"):
        old, new = before.get(field, {}), after.get(field, {})
        if old == new:
            continue
        changed = (k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
        entries = {k: {"before": old.get(k), "after": new.get(k)}
                   for k in sorted(changed)}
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
        assign_item(state, key, owner)
        cmd = dict(type="introduce_item",item=key)
        message = f"Established {item.name} ({item.placement})."
        snapshot = GameState.model_validate(state)
        resolution.record(cmd, snapshot.model_dump(), message, world)
        resolution.state = snapshot.model_dump()


def resolve_action(state, text, world):
    original = GameState.model_validate(state)
    explicit = text.lstrip().startswith("/")
    fragments = [part.strip() for part in text.split(";")] if explicit else [text]
    if len(fragments) > 6:
        return Resolution(original.model_dump(), [{"status": "blocked", "message": "At most six commands are allowed in one turn."}], [])
    try:
        commands = []
        for fragment in fragments:
            if explicit and not fragment.startswith("/"): fragment = "/" + fragment
            command = parse_action(fragment)
            if command is None:
                return Resolution(original.model_dump(), [{"status": "flavor_only", "message": "No registered mechanical action matched. This text changes no backend values. Use Supported actions for hard changes."}], [])
            commands.append(command)
        return resolve_commands(original, commands, world)
    except ValueError as exc:
        return Resolution(original.model_dump(), [{"status": "blocked", "rejected": True, "message": f"No changes applied: {exc}"}], [])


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
            assign_item(trial, item, actor)
        node["message"] = apply_command(trial,actors.canonical(transfer,world,trial),world)
        GameState.model_validate(trial)
        return node["message"]

    try:
        message = chain.run(transfer,attempt)
    except ValueError:
        return "unavailable", npc["name"]+" agrees to help, but cannot make the handover."
    # A successful pickup can delete the last floor index entirely.
    state.clear()
    state.update(trial)
    return "completed", message


def _apply_consequences(chain, command, state, before, world, proposed, modifiers, action):
    effects = assess(command, world, state, INJURY_GUIDE, proposed, before)
    hits = [effect for effect in effects if "damage" in effect]
    primary = INJURIES.get(command["type"], 0)
    if command["type"] == "injury":
        primary = INJURY_GUIDE[command["severity"]]["damage"]
    if len(hits) + bool(primary) > 1:
        raise ValueError("Only one damage source per action is supported.")
    base = hits[0]["damage"] if hits else primary
    cause = hits[0]["kind"] if hits else command.get("cause", command["type"])
    review = review_damage(command, base, cause, before, world, modifiers, action)

    def damage(node):
        amount = review["final"]
        state["health"] -= amount
        node.update(message=f"{amount} health lost.", modifier_review=review)
        if hits:
            hit = hits[0]
            hit.update(damage=amount, message=f"{cause.capitalize()} against the {hit['surface']} costs {amount} HP.")
            node["message"] = hit["message"]

    if base:
        chain.run(dict(type="damage", cause=cause, base=base), damage)
    for effect in effects:
        if effect["status"] == "applied" and effect["kind"] == "noise":
            chain.run({"type": "noise"}, lambda node: node.update(message=effect["message"]))
    return effects, review


def resolve_root(chain, command, state, before, world, proposed, modifiers, action):
    """Execute one primary command and any children on the batch's working state."""
    def consequences():
        # A targeted throw nests effects inside contact, before the projectile lands.
        nonlocal effects, review
        effects, review = _apply_consequences(
            chain, command, state, before, world, proposed, modifiers, action)

    def execute(node):
        if command["type"] == "throw":
            if state["health"] == 0:
                raise ValueError("You need help at zero health.")
            effort = command["effort"]
            force = review_force(command, THROW_FORCE[effort], before, world,
                                 modifiers, action, boosted=effort == "maximum")
            result = resolve_throw(state, command, world, chain, consequences, force["final"])
            if force["checks"]:
                node["force_review"] = force
            node["message"] = "Threw " + command["item"].replace("_", " ") + "."
            if command["target"] is None:
                consequences()
            return result

        result = apply_command(state, command, world, modifiers=modifiers, action=action)
        if isinstance(result, zone.SceneEvents):
            node["events"] = result.events
            result = result.receipt()
        message, assessment = result if isinstance(result, tuple) else (result, None)
        if command["type"] == "social" and command.get("request"):
            node["fulfillment"], message = fulfill_social(chain, command, state, world)
        if assessment:
            if "force_review" in assessment:
                node["force_review"] = assessment.pop("force_review")
            node["assessment"] = assessment
        node["message"] = message
        consequences()
        return message, assessment

    effects, review = [], None
    message, assessment = chain.run(command, execute)
    if review["base"] and not any("damage" in effect for effect in effects):
        message += f" {review['final']} health lost."
    for effect in effects:
        if effect["status"] == "applied":
            message += " " + effect["message"]
    return message, assessment, effects, review


def _automatic_injuries(commands, world, state):
    """Only an explicit injury proposal needs comparison with other roots."""
    if not any(c["type"] == "injury" for c in commands):
        return set()
    automatic = {(kind, rule["surface"]) for c in commands
                 for kind, rule in reactions(c, world, state).items()
                 if kind in ("impact", "abrasion") and not rule.get("requires_detachment")}
    # A duplicate suggestion must not bypass protection from a held tool.
    automatic.update(("impact", c["target"]) for c in commands
                     if c["type"] == "apply_force" and c["method"] == "strike"
                     and c["tool"] and surface_profile(c, world, state))
    return automatic


def _primary_requests(commands, world, state, proposals, modifiers):
    """Validate all requests before running any. Keep each request's original index."""
    for entries in (proposals, modifiers):
        if entries and len(entries) != len(commands):
            raise ValueError("Each proposal group must correspond to one request.")
    commands = [actors.canonical(COMMAND_ADAPTER.validate_python(c, strict=True).model_dump(), world, state)
                for c in commands]
    if any(c["type"] == "move" for c in commands[:-1]):
        raise ValueError("Finish moving before acting in the next room.")
    automatic = _automatic_injuries(commands, world, state)
    contacts = set()
    for index, command in enumerate(commands):
        previous = commands[index - 1] if index else None
        if (previous and previous["type"] == "throw" and command["type"] == "apply_force"
                and command["method"] == "strike" and command["tool"] == previous["item"]
                and command["target"] == previous["target"]):
            continue  # Impact is already generated by the throw.
        if command["type"] == "injury" and (command["cause"], command["surface"]) in automatic:
            continue
        if contact := actors.contact_key(command, world):
            if contact in contacts:
                continue
            contacts.add(contact)
        yield index + 1, command, proposals[index] if proposals else (), modifiers[index] if modifiers else ()


def _record_root(result, after, world, number, command, message, assessment, effects, review):
    """A successful throw need not change its target. Report these facts separately."""
    details = {"modifier_review": review}
    if effects:
        details["consequences"] = effects
    outcome, event = result.record(command, after, message, world, **details)
    root = result.chains[-1]
    event["chain"] = root
    outcome["action_number"] = number
    for key in ("events", "fulfillment", "force_review"):
        if key in root:
            outcome[key] = root[key]
    if assessment:
        target = command["target"]
        changed = (any(edge["object"] == target for edge in outcome["relationships"])
                   or target in outcome["changes"].get("objects", {}))
        if assessment["source"] == "actor":
            changed = assessment["damage"] > 0
        outcome.update(assessment=assessment, target_changed=changed)
        if command["type"] == "apply_force":
            outcome["success"] = changed


def resolve_commands(state, commands, world, proposals=None, modifiers=None, action="", *, request_evidence=None,
                     action_texts=None):
    """One mutable working copy. Each validated boundary doubles as the next input."""
    initial = GameState.model_validate(state)
    original = initial.model_dump()
    if not commands:
        return Resolution(original, [{"status": "flavor_only", "message": "No new mechanical request was selected. Backend values are unchanged."}], [])
    if len(commands) > 6:
        return Resolution(original, [{"status": "blocked", "message": "At most six requests are allowed in one turn."}], [])
    chain = RequestChain()
    result = Resolution(original, [], [], chain.roots)
    working = initial.model_dump()
    injury_seen = False
    try:
        if request_evidence is not None and len(request_evidence) != len(commands):
            raise ValueError("Each request needs its own evidence.")
        if action_texts is not None and len(action_texts) != len(commands):
            raise ValueError("Each queued action needs its own context.")
        requests = _primary_requests(commands, world, original, proposals, modifiers)
        for number, command, proposed, adjustments in requests:
            # A cut or tear elsewhere in a compound turn must not affect this sample.
            evidence = request_evidence[number - 1] if request_evidence and command["type"] == "extract" else action
            if action_texts is not None:
                evidence = action_texts[number - 1]
                if command["type"] == "observe":
                    # Distinguish inspections of different subjects in one chain.
                    command["focus"] = evidence
            message, assessment, effects, review = resolve_root(
                chain, command, working, result.state, world, proposed, adjustments, evidence)
            if "_zone" in world and review["base"]:
                if injury_seen:
                    raise ValueError("Only one injury can be resolved at a time.")
                injury_seen = True
            if "in_flight" in working["item_owners"].values():
                raise ValueError("A projectile has no final location.")
            snapshot = GameState.model_validate(working)
            _record_root(result, snapshot.model_dump(), world, number, command,
                         message, assessment, effects, review)
        # Keep the caller's mutable result separate from the recorded snapshots.
        result.state = working
        return result
    except ValueError as exc:
        blocked = {"status": "blocked", "rejected": True, "message": f"No changes applied: {exc}"}
        return Resolution(original, [blocked], [], chain.roots)
