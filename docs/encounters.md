# Contextual encounters and capabilities

[Handbook](README.md) · [World data](../world.json) · [Resolver](../zone.py) · [Requests](../rules.py)

## Why it changed

A threat used to cause a baton hit automatically. Freeing a prisoner also committed that character to help. Both shortcuts collapsed an NPC decision into a trigger. The live interpreter now proposes a response to an exchange during the existing interpretation call. The narrator receives the resolved result.

Player attacks use [actor impacts](actor-impacts.md). The social response remains a separate decision.

A dance invitation exposed a second problem. The interpreter used item permission to represent accepting a challenge. Free-form choices now travel separately from access, travel and combat.

## Acquaintance and introductions

Each NPC has an `acquainted` property in the [registry](registry.md). The default is false. Define `unknown_name` as a public description such as "the warden". The legacy inn starts with established acquaintances. New actors default to strangers.

Names are disclosed during ordinary social actions. The interpreter decides whether the NPC answers. For example, a willing speaker can use this request.

```json
{"type":"social","actor":"pipkin","response":"speak","disclosures":["name"]}
```

The backend supplies the value from the actor record. The first supported field is name. Future disclosure types need a validated source and a place to store what the player learned. A guess, a nickname or a refusal leaves acquaintance unchanged. The normal turn transaction saves acquaintance per NPC and per game. A failed batch or narration commits nothing. Legacy introduce responses are translated to this same request.

The narrator receives real names and acquaintance status for the local cast so that it can portray the right people. A new disclosure authorizes use of that name during the current exchange. Before then, the narrator uses the public role. [Identity filtering](../identity.py) masks undisclosed identities in game messages, summaries, confirmation labels and exported diagnostics. Raw internal traces retain the actual prompts.

For a single social exchange, a narrow check catches explicit self-introductions such as "They call me Whisker" when they conflict with the record. Other phrasing still relies on the narrator following the cast profile. Earlier invented nicknames in saved prose do not rename the actor.

Try **Talk to the guard** followed by **Ask the guard his name**. Demo actors introduce themselves on a direct name question. Live actors can decline.

## Ordinary reactions

The default social response is `express`. The interpreter supplies a public intent and optional observable behavior. The narrator follows the choice, improvises the details and carries the decision into the continuity summary. The actor must be present and able to respond. The optional player_intent describes what the player hopes to achieve. The NPC's intent and attitude describe their independent response. Express can change hostility. Becoming hostile withdraws permission and assistance, while calming down grants neither. Express cannot use equipment or strike. No extra model call is needed.

```json
{
  "type": "social",
  "actor": "renn",
  "response": "express",
  "decision": "accepted",
  "subject": "dance challenge",
  "intent": "Accept the challenge",
  "discretionary": "Renn answers the last step with a stiff bow."
}
```

This is one possible decision. The NPC can also decline, stall or propose something else. The player can invite an actor to participate without deciding the answer. The exchange remains in the turn history. The actor retains a [personal memory](npc-memory.md) of direct exchanges. Authored personality stays intact.

## Willingness and capability

A watchroom exchange exposed the difference. The interpreter chose to help, an unsupported permission request lost that choice, and the narrator declined instead. A social command now records the choice once. Subject and intent are open text. A decision can be accepted, refused or a counteroffer. Leave it unset for conversation without a choice.

An accepted exchange may include one immediate request. The first supported effect is give. For example, a ferry pilot could supply a spool.

```json
{
  "type": "social",
  "actor": "pilot",
  "response": "express",
  "decision": "accepted",
  "subject": "spool",
  "intent": "Help mend the net",
  "request": {
    "type": "give",
    "item": "spool",
    "target": "player",
    "discovery": {"name": "spool", "material": "wood", "size": "small"}
  }
}
```

The actor is the giver. Existing ownership takes precedence, followed by a local soft prop. Discovery is optional and supplies a plausible mundane find only when the object is unregistered. The model judges plausibility. The backend checks reach, identity, explicit absences, portability and ownership, then runs the ordinary transfer as a child request. A failed child keeps the agreement and records unavailable. A later failed root request still rolls back the batch.

The narrator receives the decision and fulfillment result. The item promotion fallback is disabled for turns with a decision, so a second account cannot issue another gift. A limited English continuity check catches explicit reversals in single-outcome turns. Ambiguous prose and compound turns still depend on the narrator following the result. Actor memories retain the choice and the result of any attached request.

## Decision boundary

An authored NPC can have an `agency` profile. A local profile supplies status, goals, personality, reach, equipment and disposition. The model can propose a `social` command with actor, response, attitude, optional tool and a short reason. The player's evidence belongs to the surrounding candidate. The optional reason stays out of the narrator prompt. Intent and discretionary text should contain only public information.

| Proposal | Backend checks or result |
|---|---|
| Speak or refuse | A present, capable actor can respond. Refusal only cancels an existing commitment when its subject matches that commitment. |
| Become hostile | Withdraw permission and assistance. Hostility alone costs no HP. |
| Permit | The subject must name the controlled item and the actor must be non-hostile. The player still needs to take it. |
| Assist | The subject must match the capability. The actor must be willing, free, capable and able to reach the configured destination. Agreement and travel persist. |
| Strike | The actor must be present, hostile, free, able to reach the player and equipped with a valid impact tool. Existing injury rules determine damage. |

For live proposals, `scope_response` checks the subject against the current evidence. Item names, pickup aliases, capability names and optional agency `topics` identify the relevant interaction. A mismatched permission or assistance proposal becomes a free-form reaction. An unrelated refusal leaves existing commitments intact. Indirect references can miss this check. A matching topic by itself does not establish consent.

The backend checks structural facts. The model judges whether a particular argument or threat warrants the response. There is no separate NPC reasoning call. The demo uses restricted wording and conservative scripted choices to support offline regression tests.

## Authoring another obstacle

In the world's `_zone.rooms`, define exits with barriers, local mechanism IDs, prerequisites, completion flags and required capabilities. Define matching item uses or helper capabilities. A named tool must be suitable and held. When no tool is named the resolver can use an agreed local helper or a suitable held item. A mechanism can require a specific key pattern such as `unlock:VII`.

For example, a damaged wheel requires `prevent_reverse`. A held tool or an NPC who has agreed to help can supply that capability. A separate ferry fixture requires `tension` and uses a grappling hook or pilot instead.

## Current limits

Capabilities are authored tags. An improvised wedge still requires a recognised property or capability before it can satisfy a mechanism. Social strikes are a bounded response with no full combat exchange. Actors have no autonomous schedules, independent sensory memories or learned beliefs yet. The inn and some cell-specific discovery, injury and demo code remain specialised.

Run `python -m unittest -v test_zone test_encounters` to exercise the prison, alternate responses through mocked model calls, invalid equipment, travel and the ferry.

## Directing a roleplay response

An improvised contest could stall even after repeated encouragement. In Story action mode, use a standalone direction to choose a participant's response for one turn.

- `/force warden to accept` refers to the current challenge.
- `/force the guard to accept the flexing competition` names the subject explicitly.
- `/force the prisoner to decline the invitation` works with another present participant.

The parser requires one identifiable, present and conscious participant. The direction uses an ordinary expressive response with unchanged attitude. It cannot authorize combat, access, movement or item transfers. The opening sentence establishes the choice. The narrator improvises the follow-through using recent history. The game assumes the named invitation exists without tracking a formal contest or determining its winner.

The response counts as an encounter for familiarity and memory. The raw direction remains visible in the transcript and diagnostics, and is omitted from recent roleplay context. Ordinary speech continues to leave the decision up to the NPC.

### Reaction buttons

After a social exchange, Direct the scene offers three optional next beats under the composer. A recent challenge gives the participant an acceptance option. Otherwise the first choice is agreement by gesture. The narrator can supply two alternative spoken lines in the same call. Older saves, offline turns and missing lines use defaults. Unselected lines are options only.

A click spends a turn and preserves the draft. The server resolves the chosen index against the current revision and participant, using the same expressive direction path as /force. Choices expire after that turn and are hidden during confirmation or inspection mode.
