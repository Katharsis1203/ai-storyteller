# Player interface and read-only inspection

[Handbook](README.md) · [web/index.html](../web/index.html) · [main.py](../main.py) · [engine.py](../engine.py)

## Automated playthroughs

Open Playtest from the header. The runner creates a separate save on Start fresh test. Choose the prison route, copy prompts from the active browser save, or enter one action per line. Copying includes committed player inputs, including direction commands. The narrator can respond differently on each run. Last script restores the last sequence started in this browser.

The page submits one request at a time with a stable request ID. Auto-confirm applies previews only in the test save. A clarification or error pauses the queue. Edit the first remaining line and resume. Blocked story outcomes count as saved turns and are flagged in the log. Pause takes effect after the current request. End test keeps the save. Open test save explicitly switches the main game to that save. Download log exports the normal process backlog.

Keep the tab open. Refreshing or closing it stops the queue, though a request already sent can still finish. Groq runs wait 61 seconds between turns. A short rate limit during a model call can retry that stage twice using the provider delay plus a small margin. Daily limits, long delays and other errors pause the run. The delay is conservative and cannot reserve quota shared by other sessions. Demo runs use a brief delay and no provider calls.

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
