# Reviewing damage modifiers

[Handbook](README.md) · [modifiers.py](../modifiers.py) · [interpreter.py](../interpreter.py) · [rules.py](../rules.py) · [main.py](../main.py)

## Why it developed

The interpreter understood a padded fist but classified the wrapping as flavor. A second logical pass now evaluates proposed modifiers after the standard injury is calculated, before health is deducted.

## Current behaviour

The interpreter can propose evidence, direction, magnitude, justification and resource. A narrow fallback recognises wrapping a fist before punching. `review_damage` checks current evidence, ownership, item uses or location cues. Each direction is capped at one point. Standard equipment checks use a fixed amount. For [contextual proposals](discretion.md), slight differences earn no adjustment. Moderate and significant differences share the one-point limit.

## Worked example

A punch starts at 1 HP. Without clothing, stage 4b reports rejection. With a held item supporting `decrease_impact_damage`, verified padding can reduce that to zero. At 1 HP the player survives without a temporary death or refund.

## What to watch when extending it

The current adjustable outcome is player damage. Review cannot invent a base hit. Include tests for missing equipment, repeated bonuses, preparation order and the final HP cap.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_protection_before_hp_write_and_no_duplicate_bonus
```
