# Turn lifecycle

[Handbook](README.md) · [main.py](../main.py) · [rules.py](../rules.py) · [engine.py](../engine.py)

## Why it developed

The early tavern tests exposed a problem with treating prose as a receipt. The engine now separates what a player asks for, what the rules permit and what actually gets saved.

## Current behaviour

`run_turn` loads a revision and records the attempt. It routes inspections locally, interprets new actions or reloads confirmed commands, and resolves them against a copy. The narrator receives the provisional result. A successful transaction saves the story, summary, state, changes and events together.

## Worked example

A player can try to pull a bar and fail to move it. That is a valid story turn. A provider failure during narration leaves the revision unchanged. A blocked batch may still produce a saved description of the failed attempt.

## What to watch when extending it

Follow one turn through [interpretation](interpretation.md), [resolution](resolution.md), [narration](narration.md) and [saving](persistence.md). When debugging, compare the target revision with the committed revision before counting effects.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_valid_batch_has_ordered_events_and_preserves_input
```
