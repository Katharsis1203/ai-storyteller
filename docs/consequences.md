# Secondary consequences

[Handbook](README.md) · [consequences.py](../consequences.py) · [rules.py](../rules.py) · [world.json](../world.json)

## Why it developed

A charge once broke a bar with no consideration of the player's collision. Separating primary success from secondary effects allows an unsuccessful strike to hurt or make noise.

## Current behaviour

The interpreter may suggest consequences for each action. The backend combines ordinary contact defaults, shared `action_reactions` and fixture `reactions`. A rule can require new detachment. Unmatched proposals are excluded. A landed impact or abrasion passes through damage review.

## Worked example

A strike on the attached bar leaves it in place, costs 1 HP and rings the metal. A pull can fail quietly. A configured charge can break the bar, cost 3 HP and make noise. Stage 4a shows proposals and assessed results.

## What to watch when extending it

The [active event proposal](events.md) covers the gap between a recorded scrape during pickup and a scream that currently exists only in prose. It also describes how to avoid counting the same impact twice.

Noise is transient and does not yet alert a simulated guard. A proposed fall has no general fall handler. Provide tests for both success and resistance when adding reactions.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_resisted_force_can_still_have_consequences
```
