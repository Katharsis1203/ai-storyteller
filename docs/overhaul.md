# Architecture review and overhaul, 0.7.0

[Handbook](README.md) · [Turn lifecycle](turns.md) · [Offline benchmark](../benchmark.py)

## What was costing us

The prototype had explicit rules for ownership, damage and NPC capabilities. Those boundaries were worth keeping. The expensive part was reconstructing the same information in several places. A single HTTP handler chose the scene, interpreted actions, reviewed mechanics, built diagnostic text and managed transactions. The interpreter carried a second set of decisions about the available commands. A completed turn read every past attempt, even when the game needed only the last few. Several paths edited placement independently.

## Who owns each decision

| Question | Owner | Contract |
| --- | --- | --- |
| What API shape does the browser receive? | [main](../main.py), [game views](../game_views.py) | One consistent save snapshot, projected through the public identity view. |
| Is this a retry, a confirmation or a new action? | [attempts](../attempts.py) | Reserve the ID and journal the attempt together. A confirmed action uses the stored commands. |
| What happens next? | [turns](../turns.py) | Orchestrate the attempt, preview, narration and commit. No transaction spans a model request. |
| What is present and known? | [registry](../registry.py), [scene context](../scene_context.py), [memory](../memory.py) | Filter by room and discovery. Reconcile provisional state before narration. |
| What can the interpreter propose? | [interpreter context](../interpreter_context.py) | Derive the command guide, instructions and catalogue checks from capabilities. |
| What did the player attempt? | [interpreter](../interpreter.py), [review](../interpreter_review.py) | Keep evidence, consequences, modifiers and encounter notes paired through review. |
| What can actually change? | [rules](../rules.py), [handlers](../command_handlers.py), [chains](../chains.py) | Validate the whole batch, run ordered roots and children, record validated snapshots. |
| Who holds an object and where is it? | [relationships](../relationships.py) | Use assign_item for possession and placement. Use follow_owner when someone moves. |
| What does the narrator see? | [narration plan](../narration_prompt.py), [engine](../engine.py) | Project public outcomes once. Admit optional edits against the same scope the model saw. |
| How do we handle model errors? | [provider](../provider.py), [model input](../model_input.py) | Separate transport failures from invalid model proposals. Keep model-specific tolerances at this boundary. |
| What persists? | [storage](../storage.py), [turn commit](../turns.py) | Commit state, log, transcript, discoveries, registry, private experience, situation edits, events and attempt status together. |

The team can develop these modules in one Python process. SQLite continues to store the validated per-game snapshot, the indexed views and the historical ledger. The demo scripts live separately from live model prompting. Both use the same mechanical handlers.

## How to extend it

For a new obstacle, start with the authored feature or mechanism and reuse an existing command. A weak window latch can use attachment, material, allowed methods and condition. A clear attempt with no matching mechanical effect can stay narrative. For a genuinely new lasting effect, add its typed request, catalogue entry and handler. Test its use in another location, a later failure in the same batch, and the public facts shown to the narrator.

For a new NPC trait, decide who can see it. Store private experience with the observer, short-lived visible details in the situation, and durable game effects in the validated state. New save fields are hidden from model-facing state until explicitly selected. Include a regression case in which the actor leaves the room.

## Measurements

Run `python benchmark.py` inside the virtual environment. It uses temporary databases, mocked model replies and the real local API. The table records one comparison on the development machine against checkpoint `157e4c1`, using the same benchmark script in both trees. Time figures are medians of seven measurements after warm-up. The script checks that the requested number of events and model calls actually occurred.

| Probe | Checkpoint | 0.7.0 |
| --- | ---: | ---: |
| Normal start, interpreter input characters | 9,776 | 7,598 |
| Normal start, narrator input characters | 6,638 | 4,677 |
| Devoted start, interpreter input characters | 14,588 | 12,072 |
| Devoted start, narrator input characters | 7,322 | 5,663 |
| Six roots and 200 objects, rules only | 39.67 ms | 11.22 ms |
| Browser snapshot after 25 demo waits | 110,444 bytes | 26,373 bytes |
| Full snapshot after 25 demo waits | 110,444 bytes | 110,408 bytes |

The browser requests the latest 12 turns and four attempts. The full archive still exists. The size reduction comes primarily from fetching less history. Elapsed times depend on machine load. Prompt characters measure input volume. Real token billing, throttling, response quality and end-to-end latency depend on the provider.

A separate migration rehearsal loaded 41 existing games from a temporary copy. The original games, messages, turn changes, state events, attempts and request records matched after startup. The largest diagnostic history in that copy had 25 turns and 34 attempts. Its full response measured 200,039 bytes and its recent view 31,566 bytes.

## Remaining debt and priorities

1. **Measure real decisions.** Use the same freeform route across runs. Track accepted, corrected, blocked and missed actions alongside input tokens, output tokens and provider latency. Include a manual review of creative solutions. Mocked replies cannot measure interpretation quality.
2. **Keep monitoring save growth.** Full state snapshots still scale with all promoted objects. Ledger events and diagnostics retain detailed copies. Startup checks existing saves, and full exports read complete history. Measure disk and export growth before introducing retention or event compaction.
3. **Watch language heuristics.** English evidence, name, transfer, negation and breakage checks can misread unusual phrasing or multiple actors. Prefer a structured result and a paired positive and negative example before adding a phrase rule.
4. **Separate local play from hosting.** This is a single-user prototype. A server crash can strand a processing request. Multi-user hosting would need access controls, recovery of abandoned requests and bounded concurrency.
5. **Keep setting-specific work isolated.** The legacy inn grammar and demo fixtures retain authored examples. The world loader still uses unique location IDs. The event pool, senses, clocks and new world generation are separate design work.

## Safe fallback

The pre-overhaul source is tagged locally as `pre-overhaul-2026-12-29`. The private database snapshot is separate from Git. Stop the running server before changing versions. Test the old tag in another working tree with a copy of its matching database. Keep the current database for any new play since the checkpoint. The discovery index is derived once on startup, so mixing old code writes with a database already upgraded can leave that index incomplete.
