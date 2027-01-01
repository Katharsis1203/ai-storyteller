"""Ground ordinary objects in local descriptions and persist only meaningful changes."""
import re
from relationships import assign_item, place_on_floor
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_serializer


class ObjectRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    material: str = Field(min_length=1, max_length=40)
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


MATERIAL_WORDS = {
    "ceramic": ("ceramic","porcelain","earthenware"),
    "glass": ("glass",),
    "wood": ("wood", "wooden", "timber", "oak", "pine"),
    "masonry": ("masonry", "brick", "brickwork"),
    "iron": ("iron", "metal", "metallic", "steel"),
    "stone": ("stone", "granite", "slate", "rock"),
}
EXCLUDED = re.compile(r"\b(no|not|never|without|imagin(?:e[ds]?|ing)|absent|gone|missing|if|might|could|would|"
                      r"remember\w*|dream\w*|wish\w*|pretend\w*|recall\w*|once|yesterday|"
                      r"broken|shattered|destroyed|enchanted|magical|legendary|locked|bolted)\b|n't|n’t",re.I)


def player_first_mentions(messages):
    """A repeated player claim cannot serve as independent evidence of a prop."""
    first = {}
    for message in messages:
        for word in re.findall(r"[a-z]+",message["content"].casefold()):
            noun=word.removesuffix("s")
            first.setdefault(noun,message["role"])
    return {key for key,role in first.items() if role=="user"}


def described_surface(command, world, state):
    target = command["target"]
    if not re.fullmatch("[a-z][a-z_]{1,59}",target) or not eligible(target,world,state):
        return None
    prop = world.get("_props",{}).get(target)
    if prop:
        return material_family(prop["material"]), "soft object"
    location = world["locations"][state["location"]]
    hint = command.get("surface_hint")
    sources = [("scene", location.get("description","")), ("scene",world.get("layout",""))]
    sources.extend(("recent narration",text) for text in reversed(world.get("_recent_narration",[])))
    for source,text in sources:
        if source=="recent narration" and target in world.get("_player_introduced",()):
            continue
        for sentence in re.split(r"[.!?\n]",text.casefold()):
            if EXCLUDED.search(sentence) or '"' in sentence or '“' in sentence or re.search(r"\b(?:claims?|says?|asks?|mentions?|describes?|suppos\w*|in the past)\b",sentence):
                continue
            for family,words in MATERIAL_WORDS.items():
                match=re.search(r"\b(?:"+"|".join(words)+r")\s+"+re.escape(target.replace("_"," "))+r"s?\b",sentence)
                if not match:
                    continue
                if hint and (hint["material"]!=family or hint["quote"].casefold() not in sentence
                             or match[0] not in hint["quote"].casefold()):
                    return None
                return ("brick" if family=="masonry" else family), source
    return None


class NewItem(BaseModel):
    """A public item proposal has no authority over ownership or capabilities."""
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=60, pattern=r"^[\p{L}][\p{L}0-9 '-]*$")
    material: str = Field(default="unknown", min_length=1, max_length=40, pattern=r"^[\p{L}][\p{L} -]*$")
    placement: Literal["floor","player","npc"] = "floor"
    recipient: str | None = Field(default=None,min_length=1,max_length=80)


def item_key(name):
    return re.sub(r"[^\w]+", "_", name.casefold()).strip("_")


def reserved(world):
    names = {"player","floor","unknown","consumed","broken","in_flight",
             *world.get("items",{}), *world.get("features",{}), *world.get("locations",{}),
             *world.get("_patrons",{}), *world.get("item_uses",{})}
    names.update(world.get("items",{}).values())
    names.update(world.get("entity_facts",{}))
    for room in world.get("locations",{}).values():
        names.update(room.get("hard_surfaces",{}))
    for feature in world.get("features",{}).values():
        names.update(feature.get("pickup_names",[]))
    for npc in world.get("npcs",[]):
        agency = npc.get("agency",{})
        names.update(gear["name"] for gear in agency.get("equipment",{}).values() if "name" in gear)
        names.update([npc["id"], npc["name"], *agency.get("names",[]), *agency.get("equipment",{})])
    return {item_key(n) for n in names}


def available_key(name, state, world, *, derived_from=None):
    key = item_key(name)
    unavailable = world.get("_reserved_items")
    if unavailable is None:
        unavailable = reserved(world)
    # A short reference to an already promoted object must not create a second copy.
    variants = {item_key(phrase) for phrase in item_phrases(name)}
    if any(stored in variants or (stored != derived_from and
           (key in stored.split("_") or stored in key.split("_")))
           for stored in state["objects"]):
        return None
    if not key or key in unavailable or key in state["item_owners"] or key in state["objects"]:
        return None
    return key


class Prop(BaseModel):
    """A local observation, with no owner, powers or mechanical authority."""
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    name: str = Field(min_length=2,max_length=50,pattern=r"^[\p{L}][\p{L}0-9 '-]*$")
    material: str = Field(default="unknown",min_length=1,max_length=36)
    size: Literal["small","medium","large","fixed"] = "small"
    condition: Literal["sound","worn","fragile"] = "sound"
    position: str = Field(default="",max_length=70)


def material_family(material):
    for family, words in MATERIAL_WORDS.items():
        if material.casefold() in words:
            return "brick" if family=="masonry" else family
    return material.casefold()


def eligible(name,world,state, *, derived_from=None):
    if not available_key(name,state,world,derived_from=derived_from):
        return False
    words = set(item_key(name).split("_"))
    room = world["locations"][state["location"]]
    return not words.intersection(room.get("absent_scenery",()))


def ordinary_material(name, material=""):
    return not re.search(r"\b(?:magic\w*|enchanted|legendary|keys?|money|coins?|gold|silver)\b",
                         name+" "+material, re.I)


def ordinary_find(key,prop):
    """Discovery may supply a mundane portable item, never a special capability."""
    return bool(prop and item_key(prop["name"])==key and prop["size"] in ("small","medium")
                and ordinary_material(prop["name"], prop["material"]))


# These are available body materials. The interpreter names the resulting item.
# Worlds can override them and optionally supply defaults for exact shortcut phrases.
PERSONAL_MATERIALS = ("hair", "sweat", "saliva", "tears")
SAMPLE = re.compile(
    r"(?:i )?(?:pull out|pluck(?: out)?|tug out|yank out|gather|collect|take|remove) "
    r"(?:(?:a|one|some(?: of)?|a few) )?(?:(?:small )?(?P<unit>patch|tuft|lock|clump|strand|strands|piece|handful) of )?"
    r"my (?:own )?(?P<material>[\w -]{2,36}?)"
    r"(?:,? (?:and |then |and then )(?:i )?(?:"
    r"(?:keep|save|collect|pocket) (?:it|them)|"
    r"(?:put|add|place|store|slip) (?:it|them) (?:in|into|to) (?:my |the )?inventory))?")


def personal_sample(text, world):
    """Recognise an entire, present extraction. Merely mentioning a source is insufficient."""
    phrase = " ".join(text.casefold().split()).rstrip(".!")
    match = SAMPLE.fullmatch(phrase)
    if not match:
        return None
    material = match["material"]
    materials = world.get("personal_materials", PERSONAL_MATERIALS)
    if material not in materials:
        return None
    name = materials.get(material) if isinstance(materials, dict) else None
    if not name and material == "hair":
        unit = match["unit"]
        name = f"{unit if unit and unit != 'patch' else 'tuft'} of {material}"
    if name:
        return Prop(name=name, material=material).model_dump()


def sample_options(action, world):
    """Compound actions still go through normal interpretation and batch validation."""
    options = {}
    for clause in re.split(r"[.;!\n]+|,\s*then\s+|\s+and then\s+", action, flags=re.I):
        if prop := personal_sample(clause, world):
            options[item_key(prop["name"])] = prop
    return options


def prop_record(key,prop,state,source):
    properties = {"size":prop["size"],"initial_condition":prop["condition"]}
    if prop.get("position"):
        properties["position"] = prop["position"]
    return dict(name=prop["name"], material=material_family(prop["material"]),
                source=source,condition="intact",location=state["location"],properties=properties)


def observed(name,text):
    """Dialogue alone, negation and imaginary examples don't establish an object."""
    text = re.sub(r'["\u201c][^"\u201d]*["\u201d]', ". ", text.casefold())
    return any(re.search(r"(?<!\w)"+re.escape(name.casefold())+r"(?!\w)",s)
               and not EXCLUDED.search(s) for s in re.split(r"[.!?;\n]+",text))


def inferred_subjects(text):
    materials = "|".join(word for words in MATERIAL_WORDS.values() for word in words)
    return set(re.findall(r"\b(?:"+materials+r")\s+([a-z]{2,32})\b",text.casefold()))


def item_phrases(name):
    """Equivalent forms such as cheese wedge and wedge of cheese."""
    name = name.casefold().replace("_"," ")
    yield name
    if " of " in name:
        unit,content = name.split(" of ",1)
        yield content+" "+unit
    elif " " in name:
        content,unit = name.rsplit(" ",1)
        yield unit+" of "+content


def pickup_key(name,world,state):
    key = item_key(name)
    if key in state["objects"] or key in state["item_owners"] or key in world.get("_props",{}):
        return key
    if key in world.get("_reserved_items",()) or key in world.get("items",{}) or key in world.get("features",{}):
        return key
    matches = [k for k,obj in state["objects"].items() if obj["location"]==state["location"]
               and state["item_owners"].get(k)=="floor"
               and (key in k.split("_") or key.replace("_"," ") in item_phrases(k))]
    return matches[0] if len(matches)==1 else key


def placed(name, text, placement="floor", explicit=False):
    """Require an actual object in prose. A wish or quoted promise alone is insufficient."""
    text = re.sub(r'["\u201c][^"\u201d]*["\u201d]', ". ", text.casefold())
    text = re.sub(r"\bsays? nothing more,?", " ", text)
    noun = r"(?<!\w)(?:" + "|".join(map(re.escape,item_phrases(name))) + r")(?!\w)"
    for sentence in reversed(re.split(r"[.!?;\n]+", text)):
        if not re.search(noun,sentence):
            continue
        if EXCLUDED.search(sentence) or re.search(r"\b(?:dream|promise|hope|wants?|says?|asks?|claims?|pretends?|requests?)\b",sentence):
            continue
        if placement == "player":
            if re.search(r"\b(?:almost|unless|whether|before|perhaps|tries|seems?|appears?|tomorrow|later)\b",sentence):
                continue
            if name.casefold() in deliveries(sentence) or re.search(r"\b(?:hands?|gives?|passes?|offers? and hands?) (?:you|it to you)\b|\binto your (?:hand|palm|pocket)", sentence):
                return True
        elif re.search(noun + r",?\s+(?:placing|setting|putting|laying|dropping|sliding|and (?:places|sets|puts|lays|drops))"
                       r"\s+it\s+(?:on|onto) (?:the )?(?:\w+ ){0,2}(?:floor|ground)\b",sentence):
            if not re.search(r"\b(?:will|may|plans?|promises?|almost|tries|refuses?|before placing)\b",sentence):
                return True
        elif explicit and not re.search(r"\b(?:places?|sets?|puts?|drops?|lays?|slides?|leaves?|tosses|toss|left|placed|dropped|laid)\b",sentence):
            continue
        elif (explicit and re.search(r"\b(?:floor|ground|at your feet|within reach)\b",sentence)) or re.search(noun + r"(?:\s+(?:is|lies?|lying|rests?|sits?|falls?|lands?|drops?|down|now)){0,3}"
                                    r"(?:\s+\w+ly)?\s+(?:on|onto) (?:the )?(?:\w+ ){0,2}(?:floor|ground)\b", sentence):
            return True
    return False


def player_claims(messages):
    """Exclude a player's invented placement while allowing a request for an NPC gift."""
    claims = set()
    for message in messages:
        if message["role"] == "user":
            text = message["content"].casefold()
            if re.search(r"\b(?:there is|there's|i find|i see|i spot|i conjure|i create)\b", text):
                claims.update(re.findall(r"\w+",text))
    return claims


def deliveries(text, recipient="you"):
    """Extract short concrete noun phrases only from completed third-person handovers."""
    text = re.sub(r'["\u201c][^"\u201d]*["\u201d]', ". ", text.casefold())
    who = re.escape(recipient.casefold())
    verb = r"(?:hands|gives|passes)"
    noun = r"(?:an? |the |some )?([a-z][a-z'-]*(?: [a-z][a-z'-]*){0,5}?)"
    patterns = [
        rf"\b{verb} {who} {noun}$",
        rf"\b{verb} {noun} to {who}$",
        rf"\b(?:pulls out|takes out|produces|retrieves|draws) {noun},? (?:and |then ){verb} it to {who}$",
    ]
    if recipient=="floor":
        patterns = [rf"\b(?:places|sets|lays|drops|puts) {noun} (?:on|onto) (?:the )?(?:\w+ )?(?:floor|ground)$"]
    for sentence in re.split(r"[.!?;\n]+",text):
        sentence = sentence.strip()
        if EXCLUDED.search(sentence) or re.search(
                r"\b(?:will|may|can|asks?|says?|promises?|refuses?|unless|before|whether|almost|tries|claims?|"
                r"tomorrow|later|perhaps|seems?|appears?|gold|silver|coins?|keys?|money|access|permission)\b",sentence):
            continue
        for pattern in patterns:
            match = re.search(pattern,sentence)
            if not match or not sentence[:match.start()].strip() or sentence.startswith(("you ","i ","we ")):
                continue
            name = match[1].split(" of ")[-1]
            if re.search(r"\b(?:it|them|him|her|his|you|your|me|us|and|or|to|from|in|on|with|a|an|the|"
                         r"nod|smile|glance|look|wink|grin|warning|answer|advice|chance|hand|moment)\b",name):
                continue
            if 2 <= len(name) <= 60 and len(name.split())<=4:
                yield name


def claims_acquisition(text):
    """Detect completed pickups on turns where no acquisition was possible."""
    prose = re.sub(r'["“][^"”]*["”]', ". ", text.casefold())
    for sentence in re.split(r"[.!?;\n]", prose):
        if re.search(r"\b(?:no|nothing|never|not|without|cannot|unable|if|might|could|would|"
                     r"try|tries|attempt|attempts|fail|fails|wish|want|wanted)\b|n['’]t", sentence):
            continue
        if re.search(r"\b(?:you (?:now |successfully )?(?:pick up|collect|acquire|pocket|receive|obtain)"
                     r"|(?:in|into|to) (?:your |the )?inventory|into (?:your |the )?pocket"
                     r"|(?:hands|gives|passes) you)\b", sentence):
            return True
    return False


def enforce_ownership(text, state, labels):
    """Replace only direct contradictions about a specific local, tracked object."""
    original = re.split(r"(?<=[.!?])\s+|\n+",text)
    sentences = original.copy()
    for key,obj in state["objects"].items():
        owner = state["item_owners"][key]
        if obj["location"] != state["location"] and owner!="player":
            continue
        name = obj["name"]
        noun = r"\b"+re.escape(name)+r"\b"
        for i,s in enumerate(sentences):
            if not re.search(noun,s,re.I) or re.search(r'["\u201c\u201d?]|\b(?:if|might|could|would|remember)\b',s,re.I):
                continue
            held = re.search(r"\byou (?:still )?(?:hold|carry|have|pick up) (?:the |a )?"+noun,s,re.I)
            loose = re.search(noun+r" (?:is|lies|rests|sits|remains) (?:still )?on the (?:floor|ground)",s,re.I)
            gone = re.search(r"\bthere is no "+noun+"|"+noun+r" (?:is|remains) (?:missing|gone|absent)",s,re.I)
            damaged = re.search(noun+r" (?:is broken|shatters|breaks|splinters)\b",s,re.I)
            received = name.casefold() in deliveries(s)
            if owner=="broken":
                if received or held or loose or re.search(noun+r" (?:is|remains) intact",s,re.I):
                    sentences[i] = f"The {name} is broken."
            elif gone or ((held or received) and owner!="player") or (loose and owner!="floor") or damaged:
                if owner=="player":
                    sentences[i] = f"You have the {name}."
                elif owner=="floor":
                    position = obj.get("properties",{}).get("position","on the floor")
                    sentences[i] = f"The {name} is {position}."
                else:
                    sentences[i] = f"{labels.get(owner,'Someone else')} has the {name}."
    return text if sentences==original else " ".join(sentences)


def proposed_items(reply, aliases):
    """Prefer structured proposals, then check completed deliveries and older room links."""
    items = list(reply.new_items)
    for placement,recipient in (("player","you"),("floor","floor")):
        for name in deliveries(reply.narration,recipient):
            if not any(set(item_key(i.name).split("_")) & set(item_key(name).split("_")) for i in items):
                items.append(NewItem(name=name,placement=placement))
    for note in reply.situation_updates:
        if note.operation != "add" or len(note.entities) != 1:
            continue
        entity = note.entities[0]
        if entity in aliases or not re.fullmatch(r"[a-z][a-z_]{1,59}",entity):
            continue
        words = entity.split("_")
        candidates = [" ".join(words), *words]
        for name in candidates:
            if len(name) >= 2 and placed(name,note.detail) and placed(name,reply.narration):
                if not any(item_key(i.name)==item_key(name) for i in items):
                    items.append(NewItem(name=name))
                break
    return items[:3]


def recover_loose_item(target, world, state):
    """Recover a loose prop from a committed local scene, including older saves."""
    name = target.replace("_"," ").strip()
    if not re.fullmatch(r"[^\W\d_][\w '-]{1,59}",name) or not eligible(name,world,state):
        return None
    if set(name.split()) & world.get("_player_claims",set()):
        return None
    for text in reversed(world.get("_local_prose",())):
        if not any(re.search(r"\b"+re.escape(phrase)+r"\b",text,re.I) for phrase in item_phrases(name)):
            continue
        if placed(name,text):
            return dict(name=name,material="unknown",source="recent narration",
                        condition="intact",location=state["location"])
        if re.search(r"\b(?:no|gone|missing|removed|eaten|consumed|destroyed|no longer|takes|took)\b",text,re.I):
            break
    return None


def promote(state, target, material, source, world=None):
    if prop := (world or {}).get("_props",{}).get(target):
        return state["objects"].setdefault(target,prop_record(target,prop,state,source))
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
    assign_item(state, target, "broken")
    result=f"The {target} breaks."
    if material=="wood":
        part="leg" if target in {"stool","table","chair","bench"} else "splinter"
        key=f"{target}_{part}"
        if key in state["objects"] or key in state["item_owners"]:
            raise ValueError("That fragment is already accounted for.")
        state["objects"][key]={"name":f"Wooden {part} from the {target}", "material":"wood",
                               "location":state["location"],"condition":"intact","source":target,
                               "discretionary":[f"Broken off the {target.replace('_', ' ')}."]}
        place_on_floor(state, key)
        result+=f" A wooden {part} falls to the floor."
    return result
