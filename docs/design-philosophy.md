# Design philosophy

[Handbook](README.md) · [Prison development phase](prison-phase.md)

Seven Locks is a small place to test systems that must also work on a ship, in a village or across a kingdom. Success means a player can find a solution the author never considered and understand why it worked.

## Divide responsibility

| Layer | Owns | Example |
|---|---|---|
| World author | Circumstances, motivations, obstacles and local facts | A worn ratchet slips under load. |
| Engine | Identity, access, physical constraints and validated changes | The wheel needs support against reverse motion. |
| AI | Intent, judgement, plausible responses and language | A prisoner weighs whether to offer help. |
| Player | Goals, methods, speech and choices | The player decides whether to trust the prisoner. |

Hostility describes a relationship. It can influence a warning, a refusal or a strike. Each physical action needs its own grounds. Apply the same principle to gratitude, hunger, fear and duty.

## How to handle a new idea

1. Identify the effect the player seeks and the circumstances they established.
2. Check existing capabilities, relationships and reference guides. An unfamiliar verb can still describe an ordinary interaction.
3. Let the model propose an interpretation. Give it the relevant facts and benchmarks. Use deterministic checks for ownership, reach, prerequisites, limits and saved changes.
4. Introduce a new mechanic when the existing ones cannot represent a meaningful result. Test it outside the originating location.
5. Describe the effects the player can perceive. Let unsuccessful attempts have consequences when contact actually occurred. Keep private beliefs and decision evidence out of player narration.

## Make depth affordable

Register permanent details when forgetting them would change play. Use soft context for incidental details. A wet grip can matter during a turn without demanding a permanent record. Model dependencies such as grip strength once, then reuse them for climbing, fighting and tool use.

Prefer local queries and a bounded working set. Batch related judgements in existing calls. Measure prompt size, latency and invalid decisions before adding extra inference. Distant simulation, memory consolidation and background work need explicit time and revision rules before they can modify a save.

## Review every new system

- Can a different actor, item or setting use it through data alone?
- Could an equally capable substitute satisfy the requirement?
- Can the design represent refusal, uncertainty and a change of mind?
- Does the model receive only information appropriate to this decision?
- Can the player learn from an outcome without seeing a solution list?
- Does a failed save preserve the previous world?
