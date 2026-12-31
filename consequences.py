"""Secondary effects of validated actions. Only authored rules can change state."""
import zone
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from force import surface_profile


CONTACT_SOUND = {
    "iron": "A metallic clang rings out.",
    "wood": "A hollow knock sounds.",
    "stone": "A dull thud echoes.",
    "brick": "A hard knock sounds.",
    "ceramic": "A sharp clack sounds.",
    "glass": "A bright clink rings out.",
}


class ConsequenceProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["impact", "abrasion", "noise", "fall"]
    reason: str = Field(min_length=1, max_length=240)


def reactions(command, world, state):
    trigger = command["type"]
    target = command.get("source") if trigger == "extract" else command.get("target")
    feature = (world.get("features", {}).get(target, {})
               if trigger in ("apply_force", "pickup", "throw", "extract") else {})
    defaults = {}
    if trigger=="social" and command["response"]=="strike":
        npc=zone.present(world,state,command["actor"])
        weapon=zone.equipped(npc,state).get(command["tool"])
        if weapon and weapon.get("impact"):
            defaults["impact"]={"surface":weapon["name"],"severity":weapon["impact"]}
    if trigger == "apply_force" or (trigger=="throw" and command["target"]):
        method="throw" if trigger=="throw" else command["method"]
        if trigger=="apply_force":
            trigger += "." + method
        else:
            # A projectile can ring a fixture without transferring a hand injury.
            strike=feature.get("reactions",{}).get("apply_force.strike",{})
            if "noise" in strike:
                defaults["noise"]=strike["noise"]
        profile = surface_profile(command,world,state)
        if profile and method in {"strike","charge","throw"}:
            material,_ = profile
            defaults["noise"] = {"description":CONTACT_SOUND.get(material, "A knock sounds.")}
            if method=="charge" or (method=="strike" and not command.get("tool")):
                defaults["impact"] = {"surface":command["target"],
                    "severity":"minor" if command["method"]=="charge" or command.get("effort")=="maximum" else "trivial"}
    return {**defaults, **world.get("action_reactions", {}).get(trigger, {}),
            **feature.get("reactions", {}).get(trigger, {})}


def assess(command, world, state, guide, proposals, before):
    """Resolve once after the primary action, on the same provisional state."""
    results = []
    for kind, rule in reactions(command, world, before).items():
        if rule.get("requires_detachment") and not newly_detached(command, before, state):
            results.append({"kind":kind, "status":"excluded", "message":"The attachment held."})
            continue
        if kind == "noise":
            results.append({"kind":kind, "status":"applied", "message":rule["description"]})
        elif kind in ("impact", "abrasion"):
            amount = guide[rule["severity"]]["damage"]
            results.append({"kind":kind, "status":"applied", "surface":rule["surface"],
                            "severity":rule["severity"], "damage":amount,
                            "message":f"{kind.capitalize()} against the {rule['surface']} costs {amount} HP."})
    for proposal in proposals:
        if not any(r["kind"] == proposal["kind"] for r in results):
            results.append({"kind":proposal["kind"], "status":"excluded",
                            "message":"No matching rule for this action and target."})
    return results


def newly_detached(command, before, after):
    """Only the targeted ownership edge matters, no need for a full snapshot diff."""
    target = command.get("target")
    return (target not in before["item_owners"] and after["item_owners"].get(target) == "floor")
