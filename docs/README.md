# AI Storyteller developer handbook

The player describes an attempt. The interpreter proposes requests, the backend decides what changes, and the narrator describes the result. Start with [the turn lifecycle](turns.md) or the [installation guide](../README.md).

**Snapshot** · 29 December 2026 · App 0.7.0 · Rules `resolution-2`

[Architecture review, component ownership, benchmarks and remaining debt](overhaul.md)

## Prison development phase

- [Physical relationships and shared object traits](relationships.md)
- [Design philosophy and engineering principles](design-philosophy.md)
- [System maturity, roadmap and exit criteria](prison-phase.md)
- [Actor identity, physical impacts and incapacity](actor-impacts.md)
- [Contextual NPC decisions and capability checks](encounters.md)
- [NPC memories and opinions](npc-memory.md)
- [Current situation and temporary facts](situation.md)

## Follow a thrown brick

In a fresh cell, try “I pull out the loose brick and pick it up.” Then try “I throw the loose brick at the cell door.” Examine the saved ledger and stage 4c of the backlog.

| Question | Read |
|---|---|
| Why is the brick available? | [Discovery](perception.md) and [detachment](force.md) |
| Why can the player throw it? | [Ownership](ownership.md) and [throwing](throwing.md) |
| Where does the impact get its force? | [Inheritance](inheritance.md) |
| Why can noise occur when the door holds? | [Consequences](consequences.md) |
| What happens if narration fails? | [Saving and retries](persistence.md) |

## How a turn works

- [Turn lifecycle](turns.md)
- [Interpreting player intent](interpretation.md)
- [Confirmation and clarification](review.md)
- [Narrative fallback and unavailable actions](fallback.md)
- [Typed requests and atomic batches](resolution.md)

## Story, operations and diagnostics

- [Narration and continuity](narration.md)
- [Model integration and rate limits](provider.md)
- [Saves, retries and the event ledger](persistence.md)
- [Process backlog and debugging](diagnostics.md)
- [Player interface and read-only inspection](interface.md)

## World facts and objects

- [Seven Locks walkthrough and encounter rules](seven-locks.md)
- [World definitions and save boundaries](world.md)
- [Relational entity registry](registry.md)
- [Hard and soft memory](memory.md)
- [Discovery and context filtering](perception.md)
- [Inventory, ownership and pickup](ownership.md)
- [Promoting narrative objects](promotion.md)

## Physical interactions

- [Material references and physical contact](physics.md)
- [Applied force and fixture detachment](force.md)
- [Discretionary judgement](discretion.md)
- [Injury benchmarks and health](injury.md)
- [Reviewing damage modifiers](modifiers.md)
- [Secondary consequences](consequences.md)

## Chained requests

- [Throwing and projectile damage](throwing.md)
- [Request chains and rollback](chains.md)
- [Request-chain inheritance](inheritance.md)

## Legacy Wagonwheel Inn mechanics

- [Purchases and consumption](purchases.md)
- [Giving and returning items](transfers.md)
- [Recovery and finite resources](recovery.md)
- [Challenge letter and quest flags](challenge.md)

## Proposed world simulation

These chapters describe future behaviour. The existing [consequence rules](consequences.md) and [discovery filters](perception.md) remain the current implementation.

- [Universal consequences, active events and timing](events.md)
- [Actor senses, masking, thresholds and reactions](senses.md)

## Keeping the handbook current

Each chapter records the design problem, current implementation, a worked case and a test. The development notes describe the reasons for changes observed during prototyping. They do not reconstruct a dated commit history.

When a behaviour changes, update the relevant chapter and add a regression example that would fail under the old behaviour. Link new chapters here. Keep planned features separate from the implemented contract. Dice checks, world time and active sensory events remain proposals. NPC memories and opinions are already stored per save.

From the project root, run `python -m unittest -q` in the virtual environment. To select a chapter's test, use `python -m unittest -v -k test_chain_inheritance_is_scoped_to_ancestors` with the relevant test name. The suite uses simulated model replies. It does not measure live model accuracy.

[Back to the project](../README.md)
