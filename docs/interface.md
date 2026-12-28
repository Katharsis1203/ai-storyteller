# Player interface and read-only inspection

[Handbook](README.md) · [web/index.html](../web/index.html) · [main.py](../main.py) · [engine.py](../engine.py)

## Why it developed

The HUD became a way to check the narrator against saved values. The cell later required different suggestions and item names that would not reveal undiscovered scenery.

## Current behaviour

The browser remembers a game ID in local storage. New game creates a separate save. The interface reads state for health, money, inventory and location. Turn changes link back to the story. The process backlog also includes unsuccessful attempts.

## Worked example

Choose Ask about stats or use an explicit OOC marker. The server can explain the saved health and its last change without generating narration or advancing a turn. A generic in-character question can still take the ordinary story route.

## What to watch when extending it

When adding a change type, update `effectsFor`, the saved delta and the readable log together. Test keyboard use, reload and a pending decision in a browser. The offline Python suite alone does not establish visual correctness.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_ooc_questions_never_generate_or_mutate
```
