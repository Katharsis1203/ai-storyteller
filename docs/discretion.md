# Discretionary judgement

[Handbook](README.md) · [force.py](../force.py) · [interpreter.py](../interpreter.py) · [world.json](../world.json)

## Why it developed

A bare pull and a pull with a foot braced against a door originally meant the same thing. Optional circumstances let preparation influence a physical attempt.

## How a turn works

Originally each advantage required a named rule. The interpreter can now judge an unfamiliar technique in the same call that identifies the action. Its [guide](../interpreter_prompt.txt) asks how preparation changes an ordinary attempt. Each proposal names the affected outcome, direction, magnitude, evidence and a short explanation. The backend computes the amount.

| Basis | What the backend checks |
|---|---|
| technique | Current wording, some ordering and uncertainty cues, and exclusions for equipment and powers |
| run_up | Movement evidence and a location with available space. The cell allows a short run-up of up to four paces. Numeric distances in paces, steps or strides are checked. |
| fact | An exact visible subject, physical property and value from [memory](memory.md). A wet grip or slippery floor can matter even when temporary. |
| standard | Existing [damage checks](modifiers.md) for equipment and environmental cues |

Bracing now uses the general technique review. The interpreter judges available support from scene context. Fixtures no longer need a named support. The command field `discretionary` checks held equipment for cloth grip and leverage. Modifier evidence accepts one quote or up to four ordered, non-overlapping excerpts from the current turn. Technique review also accepts separated words and common verb inflections within an attempt. Matching allows reordered words inside one technique description. Distinct excerpts still follow the order of the attempt. Equipment, facts and run-ups still require direct excerpts. Keep reasoning separate and quote the technique independently of effort. New judgements travel in the action's `modifiers` list, which can address force and player damage separately.

## Example

Try "I take a running start and hurl the brick at the door" with a brick in hand in Groq mode. An ordinary throw has force 2. If the interpreter judges the run-up materially helpful and the checks pass, the throw publishes 3. Impact and projectile damage inherit 3. A maximum-effort throw already publishes 3 and gains no further bonus. A throw can still fail to damage the target.

[Review](../modifiers.py) allows one point per direction. Opposing adjustments cancel. Slight contextual differences earn zero. Existing force advantages consume the positive allowance. Damage must exist before it can be modified and health changes only after review. See stage 4b for the proposal, justification, decision and totals. The narrator receives resolved force values.

## Limits and extension

The model judges physical relevance. Evidence checks cannot prove every interpretation, detect all invented equipment or simulate geometry. The room setting is a coarse limit. The scripted demo and exact commands bypass AI judgement. Future mechanics need an explicit baseline, bounds and a point in resolution where the adjustment belongs.

Run `python -m unittest -v test_discretion` for [bounds, memory and injury tests](../test_discretion.py). The mocked model test `test_prepared_throw_review_inherited_once` in [test_app.py](../test_app.py) covers the full turn.
