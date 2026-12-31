"""Build a temporary view from visible records and committed narration."""
import re

import zone
from actors import health, condition
from objects import EXCLUDED, player_first_mentions, inferred_subjects
from relationships import placement
from perception import clean_history, visible_world

WINDOW = 12
HEALTH_TOTAL = re.compile(r"\b(?:health|hp)\b[^\d.!?\n]{0,28}(\d+)\s*/\s*(\d+)\b", re.I)
VALUES = {
    "moisture": "dry damp wet soaked",
    "temperature": "cold cool warm hot",
    "texture": "rough smooth slippery",
    "colour": "red green blue yellow black white brown grey",
    "sharpness": "sharp blunt dull",
    "material": "iron steel stone wood wooden oak pine",
}
PROPERTY = {word: key for key, words in VALUES.items() for word in words.split()}
WORDS = "|".join(PROPERTY)
CLAIM = re.compile(r'["“”]|\b(?:says?|asks?|claims?|mentions?|perhaps|seems?|was|were|may|looks?)\b', re.I)


def local_state(state, scene, action=""):
    """Select model-visible fields explicitly so future private fields stay local."""
    here = state["location"]
    held = set(state["inventory"])
    objects = {k: v for k, v in state["objects"].items() if k in held or v["location"] == here}
    relevant = set(scene.get("items", {})) | held | set(objects)
    local_hp = {npc["id"]: health(npc, state) for npc in zone.actors(scene, state)
                if npc["id"] in state.get("actor_health", {})}
    current = {k: state[k] for k in ("location", "silver", "health", "max_health", "inventory") if k in state}
    current["objects"] = objects
    current["flags"] = zone.local_flags(state, scene) if "_zone" in scene else state["flags"]
    current["item_owners"] = {k: state["item_owners"][k] for k in sorted(relevant) if k in state["item_owners"]}
    if local_hp:
        current["actor_health"] = local_hp
    if state.get("relationships"):
        relevant.update(n["id"] for n in scene.get("npcs", ())
                        if state.get("actor_locations", {}).get(n["id"], n["location"]) == here)
        for spec in zone.config(scene, here).get("mechanisms", {}).values():
            if requirement := spec.get("requires_relationship"):
                relevant.add(requirement["target"])
        links = {key: value for key, value in state["relationships"].items()
                 if key in relevant or re.search(r"\b" + re.escape(key.replace("_", " ")) + r"\b", action, re.I)}
        if links:
            current["relationships"] = links
    return current


def _local_turns(messages, recent):
    """Pair assistant messages with newest-first outcomes, stopping at real travel."""
    turns = iter(recent)
    outcomes = ()
    skip = False
    for message in reversed(messages):
        if message["role"] == "assistant":
            outcomes = next(turns, None)
            skip = any(o.get("status") == "blocked" or o.get("unresolved_effects") for o in outcomes or ())
            if not skip and any(o.get("command", {}).get("type") == "move" for o in outcomes or ()):
                break
        if not skip:
            yield message, outcomes


def local_history(messages, recent):
    """Unresolved attempts and a former room's props cannot establish local facts."""
    return [m for m, _ in _local_turns(messages, recent)][::-1]


def scene_history(messages, recent):
    """Prefer short scene notes. Fall back to excerpts on older saves."""
    notes = []
    for message, outcomes in _local_turns(messages, recent):
        if message["role"] != "assistant" or outcomes is None or not message["content"]:
            continue
        text = (outcomes and outcomes[-1].get("scene_note")) or message["content"]
        notes.append(text if len(text) <= 240 else text[:108] + " ... " + text[-125:])
    return list(reversed(notes[:WINDOW // 2]))


class Memory:
    def __init__(self, world, state, known, messages):
        self.health = (state.get("health"), state.get("max_health"))
        self.history = [dict(role=m["role"], content=clean_history(m["content"], world, known))
                        for m in messages[-WINDOW:]
                        if not (m["role"]=="user" and re.match(r"^/(?:force|reaction)\b",m["content"].strip(),re.I))]
        self.introduced = player_first_mentions(self.history)
        self.narration = [m["content"] for m in self.history if m["role"] == "assistant"]
        scene = visible_world(world, known | set(state["inventory"]))
        here = state["location"]
        room = scene["locations"][here]
        subjects = set(scene.get("items", {})) | set(scene.get("features", {})) | {here}
        subjects.update(n["id"] for n in scene.get("npcs", []) if n["location"] == here)
        surfaces = room.get("hard_surfaces", {})
        subjects.update(surfaces)
        records = {k: v for k, v in state.get("objects", {}).items()
                   if v["location"] == here or k in state["inventory"]}
        subjects.update(records)
        hard = {k: dict(scene.get("entity_facts", {}).get(k, {})) for k in subjects}
        for npc in zone.actors(scene, state):
            if npc["id"] in hard:
                hard[npc["id"]].update(condition=condition(health(npc,state)),
                                       equipment=list(zone.equipped(npc,state)))
        for key, material in surfaces.items():
            hard[key]["material"] = material
        for key, feature in scene.get("features", {}).items():
            if state["flags"].get("unlocked:" + key):
                hard[key]["locked"] = False
            relation = placement(state, scene, key)
            if relation:
                hard[key]["relationships"] = relation
            hard[key].update({k:feature[k] for k in ("integrity","discretionary","material") if k in feature})
            if "surface" in feature:
                hard[key]["material"] = feature["surface"]
            if "material" in feature.get("attachment", {}):
                hard[key]["material"] = feature["attachment"]["material"]
        for key, record in records.items():
            hard[key].update({k:record[k] for k in ("integrity","discretionary") if k in record})
            if relation := placement(state, scene, key):
                hard[key]["relationships"] = relation
            hard[key].update(record.get("properties", {}), material=record["material"],
                             condition=record["condition"])
        for key in subjects:
            if key in state.get("item_owners", {}):
                hard[key]["owner"] = state["item_owners"][key]
            if key in state["inventory"]:
                hard[key]["owner"] = "player"

        inferred = inferred_subjects(" ".join(self.narration))
        subjects.update(inferred - self.introduced - set(world.get("features", {}))
                        - set(room.get("absent_scenery", ())))
        names = "|".join(re.escape(k.replace("_", " ")) for k in sorted(subjects))
        self.pattern = re.compile(
            rf"\b(?P<before>(?:(?:{WORDS})\s+){{0,3}})(?P<name>{names})s?\b"
            rf"(?:(?:'s|’s)?\s+(?P<part>grip|handle|blade))?"
            rf"(?:\s+(?:is|are|feels?|remains?)\s+(?P<after>(?:{WORDS})(?: and (?:{WORDS}))*)\b)?")
        self.facts = {}
        self.sources = {}
        for text in self.narration:
            for key, prop, value in self.observations(text):
                self.facts.setdefault(key, {})[prop] = value
                self.sources.setdefault(key, {})[prop] = "narration"
        for key, props in hard.items():
            if props:
                self.facts.setdefault(key, {}).update(props)
                self.sources.setdefault(key, {}).update(dict.fromkeys(props, "backend"))

    def observations(self, text):
        for sentence in re.split(r"[.!?\n]", text.casefold()):
            if EXCLUDED.search(sentence) or CLAIM.search(sentence):
                continue
            for match in self.pattern.finditer(sentence):
                key = match["name"].replace(" ", "_")
                for word in (match["before"] + (match["after"] or "")).split():
                    if word == "and":
                        continue
                    prop = PROPERTY[word]
                    if match["part"] and match["part"] != "blade":
                        prop = match["part"] + "_" + prop
                    value = "wood" if word in ("wooden", "oak", "pine") else word
                    yield key, prop, value

    def consistent_with_backend(self, text):
        """Known properties win even when older narrative language says otherwise."""
        return all(self.sources.get(key, {}).get(prop) != "backend" or
                   self.facts[key][prop] == value for key, prop, value in self.observations(text))

    def filter_summary(self, text):
        # A rolling summary cannot renew an expired observation or override saved HP.
        def current_health(sentence):
            return None in self.health or all(
                (int(hp), int(maximum)) == self.health for hp, maximum in HEALTH_TOTAL.findall(sentence))

        return " ".join(s for s in re.split(r"(?<=[.!?])\s+|\n+", text)
                        if current_health(s) and all(self.facts.get(k, {}).get(p) == v
                               for k, p, v in self.observations(s)))
