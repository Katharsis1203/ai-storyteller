"""Ground proposed requests in the player's words before the rules engine sees them."""
import json
import re
from dataclasses import dataclass

import actors
import zone
from diagnostics import stage
from intent import content_terms, intent_span
from interpreter_context import IGNORED, UNRESOLVED
from modifiers import padding_proposal
from rules import CATALOG, INJURY_GUIDE


def command_label(command, world):
    kind=command['type']
    if kind=='social':
        label = 'Exchange with '+command['actor']
        if command.get("subject"):
            label += " (" + command["response"] + " " + command["subject"].replace("_"," ") + ")"
        return label
    if kind in ('move','interact'):
        return kind.title()+' '+command['target'].replace('_',' ')
    if kind=='reposition':
        return 'Move '+command['target']+' '+command.get('relation','on')+' '+command['destination']
    if kind=='pickup':
        return "Pick up " + world['items'].get(command['target'],command['target'])
    if kind=='extract':
        source = command["source"].replace("_", " ")
        cost = {"consume": " (uses it up)", "wear": " (damages it)"}.get(command.get("cost"), "")
        return f"Collect {command['name']} from {source}{cost}"
    if kind=='throw':
        target=command.get('target')
        return 'Throw '+command['item'].replace('_',' ')+(' at '+target.replace('_',' ') if target else '')
    if kind=='apply_force':
        return f"{command['method'].capitalize()} {command['target'].replace('_',' ')}"
    if kind=='injury':
        return f"{command['severity'].capitalize()} {command['cause']} against the {command['surface']} — up to {INJURY_GUIDE[command['severity']]['damage']} HP lost"
    if kind=='buy': return f"Buy {command['quantity']} {command['product']}(s) — {command['quantity']*CATALOG[command['product']]['price']} silver"
    if kind=='give':
        name=next((n['name'] for n in world['npcs'] if n['id']==command['target']),command['target'])
        source = command.get("source","player")
        prefix = "Give" if source=="player" else f"Transfer from {source}"
        return f"{prefix} {world['items'].get(command['item'],command['item'])} to {name}"
    labels={'wait':'Wait','observe':'Look around','take_letter':'Take the letter','read_letter':'Read the letter','accept_challenge':'Accept the challenge','stub_toe':'Stub toe — 1 damage','paper_cut':'Paper cut — 1 damage','hot_kettle':'Touch hot kettle — 5 damage','hearth_rest':'Rest — up to 5 healing','use_leaf':'Use the single healing leaf — up to 2 healing','return_sword':'Ask Senna to return the longsword'}
    return labels[kind]


def surrounding_sentence(text, evidence):
    """Review the sentence containing this action, including a prefix omitted by the model."""
    match = re.search(r"(?<!\w)" + re.escape(evidence) + r"(?!\w)", text, re.I)
    if not match:
        return text
    before = max(text.rfind(char, 0, match.start()) for char in ".!?\n")
    end = match.end()
    if not evidence.rstrip().endswith((".", "!", "?")):
        after = re.search(r"[.!?\n]", text[end:])
        end = end + after.start() if after else len(text)
    return text[before + 1:end]


def absent_scenery(evidence, world):
    """A missing object must be a fact of the current room, never a global noun list."""
    here = world.get("_here", world["initial_state"]["location"])
    room = world["locations"].get(here, {})
    absent = set(room.get("absent_scenery", ()))
    if not absent:
        return None
    words = content_terms(evidence)
    # A seat can be named explicitly or through the absence of all furniture.
    if "seat" in words and "furniture" in absent:
        absent.add("seat")
    missing = (words & absent) - world.get("_available_words", set())
    if missing & {"chair", "stool", "bench", "seat"}:
        return "There is no seat here."
    if missing:
        return f"You find no {sorted(missing)[0]} here."
    return None


# Confirmation checks are conservative. The backend still validates every request.
THROW = re.compile(r"\b(throw|hurl|toss|fling)\b", re.I)
THROW_EFFORT = re.compile(
    r"\b(maximum (?:effort|force|strength)|full (?:force|strength|power)|all my (?:strength|might|power)"
    r"|as hard as i can)\b", re.I)
FORCE_EFFORT = re.compile(
    r"\b(maximum|full|all my|as hard as|as (?:strong|hard|forcefully) as possible|smash\w*|as forcefully as)\b", re.I)
PREPARATION = re.compile(
    r"\b(prepar\w*|about to|get ready|plan|testing|test its|not|without|avoid\w*|don['’]t|didn['’]t)\b", re.I)
CONTACT = re.compile(
    r"\b(?:throw|hurl|toss|fling|pull|push|bend|strik|attack|charg|rush|ram|yank|break|pry|forc|hit|smash"
    r"|tug|wrench|smack|bash|kick|punch|barg)\w*\b", re.I)
UNCERTAIN = re.compile(
    r"""\b(not|never|without|tomorrow|imagine\w*|recall\w*|don['’]t|didn['’]t|already|yesterday|remember\w*"""
    r"""|earlier|previously|still|might|maybe|perhaps|would|if|unless|later)\b|["“”]""", re.I)
HINTS = {
    "stub_toe": r"\b(stub\w*|toe)\b",
    "paper_cut": r"\b(paper|parchment|letter)\b",
    "hot_kettle": r"\bkettle\b",
    "hearth_rest": r"\b(rest\w*|relax\w*|hearth)\b",
    "take_letter": r"\b(letter|message|envelope|parchment|challenge)\b",
    "read_letter": r"\b(letter|message|envelope|parchment|challenge)\b",
    "accept_challenge": r"\b(accept\w*|agree\w*|challenge|duel)\b",
    "return_sword": r"\b(sword|longsword|senna)\b",
}
QUANTITIES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")


def physical_request(command, evidence, action, world, modifiers):
    """Repair a misclassified throw and ground effort, implements and equipment."""
    if (command["type"] == "apply_force" and command["method"] == "strike"
            and command.get("tool") and THROW.search(evidence)):
        command = dict(type="throw", item=command["tool"], target=command["target"],
                       surface_hint=command["surface_hint"])

    # Resolve uniquely named features. A named implement is not its own target.
    delimiter = (r"\b(?:at|against|towards?)\b" if command["type"] == "throw" else
                 r"\b(?:pull|push|bend|hit|charge|strike|punch|kick|smash)\b")
    target = re.split(delimiter, evidence.casefold())[-1]
    matches = {key for name, key in world.get("_targets", {}).items()
               if re.match(r"\s*(?:into )?(?:the )?" + re.escape(name) + r"\b", target)
               and key not in (command.get("item"), command.get("tool"))}
    if len(matches) == 1:
        command["target"] = matches.pop()
    if command["type"] == "throw":
        command["effort"] = "maximum" if THROW_EFFORT.search(evidence) else "normal"
        return command

    if command["effort"] == "maximum" and not FORCE_EFFORT.search(evidence):
        command["effort"] = "normal"
    lower = action.casefold()
    command["discretionary"] = [
        entry for entry in command["discretionary"]
        if entry["evidence"].strip() and entry["evidence"].casefold() in lower
    ]
    if command["method"] != "strike":
        return command

    if padding := padding_proposal(action):
        if command["tool"] == padding["required_resource"]:
            command["tool"] = None
        keys = ("affected_outcome", "basis", "required_resource", "direction")
        if not any(all(m[k] == padding[k] for k in keys) for m in modifiers):
            modifiers.append(padding)
    if not command["tool"]:
        named = {key for key, feature in world.get("features", {}).items()
                 for alias in feature.get("pickup_names", [])
                 if re.search(r"\bwith (?:my |the )?" + re.escape(alias) + r"\b", evidence, re.I)}
        if len(named) == 1:
            command["tool"] = named.pop()
    return command


def explicit_transfer(command, world, evidence):
    target = command["target"].casefold()
    quote = evidence.casefold()
    if target == "player":
        target_named = re.search(r"\b(?:me|my|i)\b", quote)
    else:
        target_named = re.search(r"\b" + re.escape(target) + r"\b", quote)
    item = command["item"]
    names = {item.casefold(), world["items"].get(item, item).casefold().replace("_", " ")}
    if item == "longsword":
        names.add("sword")
    return target_named and any(re.search(r"\b" + re.escape(name) + r"\b", quote) for name in names)


def review_command(command, evidence, action, world, label):
    """Yield confirmation reasons for a complete, model-proposed command."""
    kind = command["type"]
    sentence = surrounding_sentence(action, evidence)
    if kind == "interact":
        # A known spoken formula may accompany an independently stated action.
        spec = world.get("_local_mechanisms", {}).get(command["target"], {})
        for alias in spec.get("aliases", []):
            outside = re.sub(r'["“]' + re.escape(alias) + r'["”]', ' ', sentence, flags=re.I)
            if spec["name"].split()[0].casefold() in content_terms(outside):
                sentence = outside
    if kind == "throw" and (not THROW.search(evidence) or PREPARATION.search(sentence)):
        yield "Confirm releasing the item from your inventory."
    if kind == "apply_force":
        if PREPARATION.search(sentence):
            yield "Are you applying force now, or only preparing or testing?"
        if not CONTACT.search(evidence):
            yield "Confirm the inferred force attempt."
    if kind == "social" and command["response"] == "strike" and not re.search(
            r"\b(attack|threaten|strike|hit|punch|kick|fight|stab|assault|lunge|swing)\b", evidence, re.I):
        yield "Confirm that you intend an immediate confrontation."
    if kind == "injury":
        sentence = re.sub(r"\bas if\b", "as though", sentence, flags=re.I)
        if (not re.search(r"\b(fall(?:ing)?|(?:tumble|crash|hit|slam|bang|bump|smash|scrap|graze|collid|land|trip|slip)\w*)\b",
                          evidence, re.I)
                or re.search(r"\b(not|avoid\w*|almost|carefully|gently|imagine\w*|fell|ago|before|could|tomorrow|without"
                             r"|last night|recall\w*|remember\w*|didn['’]t|don['’]t)\b", sentence, re.I)):
            yield f"Did a new injury occur? {label}."

    conversation = (kind == "social" and command["response"] in ("express", "speak") and
                    command["attitude"] == "unchanged" and not command.get("request"))
    if not conversation and UNCERTAIN.search(sentence):
        yield "The surrounding sentence contains historical, conditional, quoted or uncertain wording. Confirm before execution."
    if kind in HINTS and not re.search(HINTS[kind], evidence, re.I):
        yield "This specific backend action was inferred without naming its cause, object or interaction. Confirm the selected blueprint."
    if kind == "give" and not explicit_transfer(command, world, evidence):
        yield "An item or recipient was resolved from context. Confirm the filled request."
    if kind == "extract":
        subject = " ".join(command[k] for k in ("source", "material", "name")).replace("_", " ")
        if not content_terms(evidence) & content_terms(subject) or PREPARATION.search(sentence):
            yield "Confirm gathering this material from the proposed source."
        if command["cost"] == "consume":
            yield "This uses up the entire source item. Confirm before proceeding."
    if kind == "use_leaf" and not re.search(r"\b(leaf|herb)\b", evidence, re.I):
        yield "The proposed treatment consumes a healing leaf that was not explicitly named. Confirm the resource use."
    if kind == "buy":
        quantity = command["quantity"]
        named = re.search(rf"\b(?:{quantity}|{QUANTITIES[quantity]})\b", evidence, re.I)
        if not named and (quantity > 1 or re.search(r"\b(beers|meals)\b", evidence, re.I)):
            yield "The purchase quantity was inferred rather than stated clearly. Confirm the quantity."


@dataclass
class PreparedRequest:
    """Keep each validated request paired with its own evidence and optional proposals."""
    command: dict
    evidence: str
    label: str
    modifiers: list
    consequences: list
    encounter: dict

    def preview(self):
        return {
            "label": self.label, "blueprint": self.command["type"],
            "arguments": {k: v for k, v in self.command.items() if k != "type"},
            "evidence": self.evidence,
        }


def prepare_request(candidate, evidence, action, world, source, mentions):
    command = actors.canonical(candidate.command.model_dump(), world)
    modifiers = [m.model_dump() for m in candidate.modifiers]
    if source == "ai" and command["type"] == "social":
        scoped = zone.scope_response(command, world, evidence)
        if scoped != command:
            mentions.append("Kept the NPC choice without changing unrelated permissions.")
        command = scoped
    if command["type"] in ("throw", "apply_force"):
        command = physical_request(command, evidence, action, world, modifiers)

    note = {}
    if command["type"] in ("social", "give", "apply_force", "throw"):
        note["evidence"] = evidence
        if candidate.reflection:
            note["reflection"] = candidate.reflection.model_dump()
    return PreparedRequest(command, evidence, command_label(command, world), modifiers,
                           [p.model_dump() for p in candidate.consequences], note)


def decide(parsed, action, world, trace, source):
    requests = []
    obstacles, unmodelled = [], []
    questions, confirmations = [], []
    mentions = []
    contacts = set()
    for candidate in parsed.actions:
        kind = candidate.classification
        mentions.append(f"{candidate.label} [{kind}] — “{candidate.evidence}” — {candidate.explanation}")
        if kind in IGNORED:
            continue
        # Preserve original model evidence in the trace. Every downstream check
        # and inferred effort uses the player's words.
        evidence = intent_span(action, candidate.evidence, candidate.command)
        if evidence is None:
            questions.append(f"Which part of this turn requests {candidate.label}?")
            continue
        if candidate.condition:
            questions.append(f"Unresolved condition: {candidate.condition}. Please specify the action to attempt now.")
        if kind in UNRESOLVED:
            if not candidate.condition:
                reason = absent_scenery(evidence, world)
                if reason or kind == "unavailable":
                    obstacles.append(dict(status="blocked", evidence=evidence,
                                          message=reason or "You cannot find what you need here."))
                else:
                    unmodelled.append(candidate.label)
            continue
        if candidate.command is None:
            questions.append(parsed.clarification or f"What would you like to do now regarding {candidate.label}?")
            continue

        try:
            request = prepare_request(candidate, evidence, action, world, source, mentions)
        except ValueError as exc:
            questions.append(str(exc))
            continue
        if contact := actors.contact_key(request.command, world):
            if contact in contacts:
                mentions.append("Repeated contact proposal merged into the first attempt.")
                continue
            contacts.add(contact)
        requests.append(request)
        if kind == "ambiguous":
            confirmations.append(f"Confirm intended action: {request.label}.")
        if source == "ai":
            confirmations.extend(review_command(request.command, evidence, action, world, request.label))

    if unmodelled and requests:
        questions.append("This turn mixes a tracked action with an effect the game cannot resolve. "
                         "Please separate them: " + ", ".join(unmodelled))
    if parsed.clarification and (requests or questions or not obstacles):
        (confirmations if requests else questions).append(parsed.clarification)
    if len(requests) > 6:
        questions.append("Please split this into at most six mechanical requests per turn.")

    raw = parsed.model_dump()
    public = {**raw, "actions": [{k: v for k, v in item.items() if k != "reflection"} for item in raw["actions"]]}
    interpreter = "the AI interpreter" if source == "ai" else source
    stage(trace, "2. Identify current actions", f"{len(parsed.actions)} mention(s) classified using {interpreter}.",
          items=mentions, data=public)
    filled = [request.preview() for request in requests]
    stage(trace, "3. Fill request blueprints",
          f"{len(requests)} complete request(s); actor identity is fixed to the player.",
          items=[f"{f['label']} | fields: {json.dumps(f['arguments'])}" for f in filled], data=filled)

    # Project into the saved proposal format only once, after filtering and deduplication.
    decision = "clarify" if questions else "confirm" if confirmations else "execute"
    result = {
        "decision": decision, "source": source,
        "question": " ".join(dict.fromkeys(questions + confirmations)) or None,
        "interpretation": raw,
        "request_labels": [r.label for r in requests],
        "commands": [r.command for r in requests],
        "consequence_proposals": [r.consequences for r in requests],
        "modifier_proposals": [r.modifiers for r in requests],
    }
    if any(r.encounter for r in requests):
        result["encounter_notes"] = [r.encounter for r in requests]
    if len(requests) > 1 and any(r.command["type"] == "extract" for r in requests):
        result["request_evidence"] = [r.evidence for r in requests]
    if decision == "execute" and not requests and not obstacles:
        result.update(narrative_only=True, unmodelled=unmodelled)
        stage(trace, "3a. Narrative fallback",
              "Describe the attempt without granting the requested lasting effect." if unmodelled else
              "Continue the story with immediate reactions only. No mechanical requests.",
              items=unmodelled)
    if obstacles:
        result["obstacles"] = obstacles
    trace["interpretation"] = result
    return result
