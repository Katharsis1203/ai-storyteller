"""Validate situational proposals against provisional outcomes before any HP write."""
import re
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field


class FactReference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subject: str = Field(min_length=1, max_length=80)
    property: str = Field(min_length=1, max_length=60)
    value: str = Field(min_length=1, max_length=80)


Excerpt = Annotated[str, Field(min_length=1, max_length=500)]


class Modifier(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    affected_outcome: Literal["player_damage","force"]
    basis: Literal["standard","technique","run_up","fact"] = "standard"
    fact: FactReference | None = None
    direction: Literal["decrease","increase"]
    magnitude: Literal["slight","moderate","significant"]
    evidence: Excerpt | Annotated[list[Excerpt], Field(min_length=1, max_length=4)]
    justification: str = Field(min_length=1,max_length=300)
    required_resource: str | None = Field(default=None,max_length=100)


def padding_proposal(action):
    """Recover an explicit preparation even when the interpreter calls it flavor."""
    match = re.search(r"\b(?:punch|punching|punched)\b",action,re.I)
    if not match:
        return None
    prep=re.sub(r"\s+i\s*$","",action[:match.start()],flags=re.I).strip()
    if not (re.search(r"\b(?:wrap\w*|pad\w*|cushion\w*|bind\w*)\b",prep,re.I)
            and re.search(r"\b(?:fist|first|hand|knuckles)\b",prep,re.I)):
        return None
    resource=re.search(r"\b(clothing|cloth|shirt|rag|sleeve|towel)\b",prep,re.I)
    if not resource or len(prep)>500:
        return None
    return Modifier(affected_outcome="player_damage",direction="decrease",magnitude="moderate",
                    evidence=prep,required_resource=resource[0].lower(),
                    justification="Wrapping the striking hand may cushion impact.").model_dump()


_CONNECTORS = frozenset("i me my myself the a an and with by using for".split())


def _word_forms(word):
    # Allow common English verb inflections without fuzzy matching object names.
    forms = {word}
    if word in {"strong", "stronger", "strength"}:
        forms.add("strength")
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) >= len(suffix) + 3:
            root = word[:-len(suffix)]
            forms.update((root, root + "e"))
            if root[-1] == root[-2]:
                forms.add(root[:-1])
    return forms


def _technique_span(part, text, cursor):
    """Match every meaningful word within the same attempt."""
    terms = [_word_forms(w) for w in re.findall(r"\w+", part) if w not in _CONNECTORS]
    if len(terms) < 2:
        return None
    # The model may reorder the description within a clause. Consume each
    # matching word once, never combining fragments across separate steps.
    remaining = terms.copy()
    start = None
    for token in re.finditer(r"[.!?;\n]|\w+", text[cursor:]):
        word = token[0]
        if word in (".", "!", "?", ";", "\n", "then", "after"):
            remaining = terms.copy()
            start = None
            continue
        forms = _word_forms(word)
        for i, wanted in enumerate(remaining):
            if forms & wanted:
                if start is None:
                    start = cursor + token.start()
                remaining.pop(i)
                if not remaining:
                    return start, cursor + token.end()
                break
    return None


def verified_excerpts(evidence, action, *, technique=False):
    """Use distinct ordered spans. Only body mechanics allow paraphrases."""
    text = action.casefold()
    cursor = 0
    parts = []
    for raw in [evidence] if isinstance(evidence, str) else evidence:
        part = raw.strip().casefold()
        if not part:
            return "", -1
        match = re.compile(r"(?<!\w)" + re.escape(part) + r"(?!\w)").search(text, cursor)
        if match:
            start, cursor = match.span()
        elif technique and (span := _technique_span(part, text, cursor)):
            start, cursor = span
        else:
            return "", -1
        parts.append(part)
    return " ".join(parts), start


def contextual_rejection(p, command, state, world, action):
    """The model judges relevance. Verify the prerequisites we can observe."""
    quote, last_start = verified_excerpts(p["evidence"], action, technique=p["basis"] == "technique")
    if not quote:
        return "Preparation could not be grounded in this action."
    if re.search(r"\b(no|not|without|never|if|might|would|could|later|earlier|yesterday|tomorrow|recall\w*|remember\w*|imagine\w*|plan\w*|afterwards)\b|n['\u2019]t", action, re.I):
        return "Circumstance is uncertain or not current."
    if not p["justification"].strip() or p["magnitude"] == "slight":
        return "No material difference established."
    if p["required_resource"] is not None:
        return "Equipment needs a verified item use."
    room = world["locations"][state["location"]]
    if p["basis"] == "fact":
        fact = p["fact"]
        if not fact:
            return "Missing property reference."
        subject = fact["subject"]
        relevant = {state["location"], *room.get("hard_surfaces", {})}
        relevant.update(command.get(k) for k in ("item","target","surface","tool"))
        if subject not in relevant or fact["property"].split("_")[-1] not in {
                "texture","temperature","moisture","sharpness"}:
            return "No relevant physical property."
        if world.get("_facts", {}).get(subject, {}).get(fact["property"]) != fact["value"]:
            return "Property absent or contradicted by current facts."
        return None
    if p["fact"] or p["basis"] not in {"technique","run_up"}:
        return "Missing or inconsistent circumstance basis."
    if command["type"] not in {"throw","apply_force","injury"}:
        return "No matching physical action."
    attempt = re.search(r"\b(throw|hurl|fling|toss|pull|push|charge|strike|punch|hit|bend|fall)\b", action, re.I)
    if attempt and (re.search(r"(?:[.!?;]|\bthen\b)", action[attempt.end():last_start], re.I)
                    or re.search(r"\b(?:after|then)\b", quote)):
        return "Preparation must precede or accompany the action."
    if re.search(r"\b(?:full (?:force|strength|power)|maximum effort|all my (?:strength|might)|as hard as i can|as (?:strong|hard|forcefully) as possible)\b", quote):
        return "Effort is already part of the base action."
    if len(quote.split()) < 2 or re.search(r"\b(magic\w*|spell\w*|enchanted|superhuman|telekin\w*|bonus|modifier)\b", quote):
        return "No grounded physical preparation."
    if re.search(r"\b(wrap\w*|pad\w*|cloth\w*|lever\w*|rope|gloves?|shield|armou?r)\b", quote):
        return "Use the dedicated equipment or support checks."
    motion = re.search(r"\b(run\w*|sprint\w*|paces?|stride\w*|back up|opposite end)\b", quote)
    # Let the interpreter judge novel techniques without a dictionary of body movements.
    if re.fullmatch(r"(?:i )?(?:throw|hurl|fling|toss|pull|push|charge|strike|punch|hit|bend|fall)"
                    r"(?: [\w-]+){0,6}[.!]?", quote) and not re.search(
                        r"\b(with|while|using|from|as|by)\b", quote):
        return "Ordinary attempt without distinct preparation."
    if p["basis"] == "run_up" or motion:
        if not motion or not room.get("run_up_paces"):
            return "Insufficient evidence of a usable run-up."
        distance = re.search(r"\b(\d+)[ -](?:paces?|steps?|strides?)\b", quote)
        if distance and int(distance[1]) > room.get("run_up_paces", 0):
            return "Requested distance exceeds verified space."
        if command.get("method") in {"pull","bend"}:
            return "Run-up incompatible with method."
    return None


def review_force(command, base, state, world, proposed, action, boosted=False):
    checks = []
    accepted = set()
    for raw in proposed:
        p = Modifier.model_validate(raw).model_dump()
        if p["affected_outcome"] != "force":
            continue
        direction = p["direction"]
        reason = contextual_rejection(p, command, state, world, action)
        if not reason and (direction in accepted or (boosted and direction == "increase")):
            reason = "Force advantage or penalty already counted."
        if not reason:
            accepted.add(direction)
        checks.append({**p,"accepted":not reason,"reason":reason or "Context supports adjustment."})
    final = max(1, base + int("increase" in accepted) - int("decrease" in accepted))
    return dict(base=base, adjustment=final-base, final=final, checks=checks)


def review_damage(command, base, cause, before, world, proposed, action):
    """Apply at most one point per direction. Never create damage from zero."""
    checks=[]
    accepted=set()
    for raw in proposed:
        proposal=Modifier.model_validate(raw).model_dump()
        if proposal["affected_outcome"] != "player_damage":
            continue
        quote,last_start=verified_excerpts(proposal["evidence"], action, technique=proposal["basis"] == "technique")
        item=proposal["required_resource"]
        direction=proposal["direction"]
        location=world["locations"][before["location"]]
        tag=f"{direction}_{cause}_damage"
        reason=None
        if not base:
            reason="No matching damage to modify."
        elif not quote:
            reason="Preparation not evidenced in this turn."
        elif re.search(r"\b(no|not|without|never|if|might|would|earlier|remember\w*|yesterday|afterwards)\b|n't|n’t",action,re.I):
            reason="Preparation is uncertain or not current."
        elif direction in accepted:
            reason="Adjustment already counted."
        elif proposal["basis"] != "standard" or proposal["fact"]:
            reason=contextual_rejection(proposal,command,before,world,action)
        elif item:
            uses=world.get("item_uses",{}).get(item,[])
            names=[item.replace("_"," "),world.get("items",{}).get(item,item)]
            if item not in before["inventory"] or before["item_owners"].get(item)!="player":
                reason=f"Required resource unavailable: {item}."
            elif not any(re.search(r"\b"+re.escape(name.casefold())+r"\b",quote) for name in names):
                reason="Named resource not evidenced."
            elif tag not in uses:
                reason="Resource has no matching effect."
            elif command.get("method")=="strike" and re.search(r"\bpunch\w*\b",action,re.I) and last_start>re.search(r"\bpunch\w*\b",action,re.I).start():
                reason="Preparation came after the punch."
            elif not re.search(r"\b(wrap\w*|bind\w*|wear\w*|worn|pad\w*|cover\w*|use|using|cushion\w*)\b",quote):
                reason="Use of resource not established."
            elif command["type"]=="apply_force" and command["method"]=="charge" and re.search(r"\b(fist|hand|knuckles)\b",quote):
                reason="Hand protection does not cover a body charge."
        elif not any(term.casefold() in quote for term in location.get("modifier_cues",{}).get(tag,[])):
            reason="No established circumstance supports this adjustment."
        if not reason:
            accepted.add(direction)
        checks.append({**proposal,"accepted":not reason,"reason":reason or "Relevant circumstance verified."})
    delta=int("increase" in accepted)-int("decrease" in accepted)
    final=min(before["health"],max(0,base+delta))
    return {"base":base,"adjustment":delta,"final":final,"checks":checks}
