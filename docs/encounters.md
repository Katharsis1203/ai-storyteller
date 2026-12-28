# Contextual encounters and capabilities

[Handbook](README.md) · [World data](../world.json) · [Resolver](../zone.py) · [Requests](../rules.py)

## Why it changed

A threat used to cause a baton hit automatically. Freeing a prisoner also committed that character to help. Both shortcuts collapsed an NPC decision into a trigger. The live interpreter now proposes a response to an exchange during the existing interpretation call. The narrator receives the resolved result.

Player attacks use [actor impacts](actor-impacts.md). The social response remains a separate decision.

A dance invitation exposed a second problem. The interpreter used item permission to represent accepting a challenge. Free-form choices now travel separately from access, travel and combat.

## Acquaintance and introductions

Each NPC has an `acquainted` property in the [registry](registry.md). The default is false. Define `unknown_name` as a public description such as "the warden". The legacy inn starts with established acquaintances. New actors default to strangers.

A present, capable NPC can choose the `introduce` social response. A successful introduction writes only that NPC's property through the ordinary save transaction, with a sparse `npc_state` override. The name can appear during the introduction itself. Refusal, proximity, guesses and ordinary conversation leave the property unchanged. A failed batch or failed narration commits nothing.

[Identity filtering](../identity.py) keeps canonical IDs inside the backend and interpreter. Unacquainted actors use role descriptions and anonymous identifiers at the narrator and player boundaries. This includes old summaries, gameplay messages, confirmation labels and exported diagnostics. Raw internal records stay intact. This is a gameplay visibility rule, not access control on the local database.

Try **Talk to the guard** followed by **Ask the guard his name**. Demo actors introduce themselves on a direct name question. Live actors can decline.

## Ordinary reactions

The default social response is `express`. The interpreter supplies a public intent and optional observable behavior. The narrator follows the choice, improvises the details and carries the decision into the continuity summary. The actor must be present and able to respond. The optional player_intent describes what the player hopes to achieve. The NPC's intent and attitude describe their independent response. Express can change hostility. Becoming hostile withdraws permission and assistance, while calming down grants neither. Express cannot use equipment or strike. No extra model call is needed.

```json
{
  "type": "social",
  "actor": "renn",
  "response": "express",
  "intent": "Accept the challenge",
  "discretionary": "Renn answers the last step with a stiff bow."
}
```

This is one possible decision. The NPC can also decline, stall or propose something else. The player can invite an actor to participate without deciding the answer. The exchange remains in the turn history. There is no permanent personality or personal-memory update.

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
