"""Secondary effects of validated actions. Only authored rules can change state."""
import zone
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from force import surface_profile


class ConsequenceProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["impact", "abrasion", "noise", "fall"]
    reason: str = Field(min_length=1, max_length=240)


def reactions(command, world, state):
    feature = (world.get("features", {}).get(command.get("target"), {})
               if command["type"] in ("apply_force", "pickup", "throw") else {})
    trigger = command["type"]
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
            sound = {"iron":"A metallic clang rings out.", "wood":"A hollow knock sounds.",
                     "stone":"A dull thud echoes.", "brick":"A hard knock sounds."}
            defaults["noise"] = {"description":sound[material]}
            if method=="charge" or (method=="strike" and not command.get("tool")):
                defaults["impact"] = {"surface":command["target"],
                    "severity":"minor" if command["method"]=="charge" or command.get("effort")=="maximum" else "trivial"}
    return {**defaults, **world.get("action_reactions", {}).get(trigger, {}),
            **feature.get("reactions", {}).get(trigger, {})}


def assess(command, world, state, changes, guide, proposals, before):
    """Resolve once after the primary action, on the same provisional state."""
    results = []
    for kind, rule in reactions(command, world, before).items():
        if rule.get("requires_detachment") and changes.get("item_owners", {}).get(command["target"], {}).get("after") != "floor":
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
