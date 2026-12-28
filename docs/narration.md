# Narration and continuity

[Handbook](README.md) · [engine.py](../engine.py) · [prompt.txt](../prompt.txt) · [narrator_prompt.txt](../narrator_prompt.txt)

## Why it developed

A childhood memory once elicited a repeat of a purchase, injury and transfer. The saved values were correct. The narrator had several overlapping copies of history, so its input was simplified.

## Current behaviour

`generate_turn` supplies filtered world data, one continuity summary or the opening, current backend results and the player's exact action last. `NarratedTurn` allows narration up to 8,000 characters and a replacement summary up to 1,800 characters. Extra fields fail validation.

The narrator sees the starting scene for a stationary turn. Travel provides the destination marked as the arrival scene. `state_before` includes the starting location and changed local fields. Ordered outcomes describe what happens now. `state_after` and `entity_facts` describe the end of the turn. Fixture attachments can supply an `on_detach` event separately from the lasting detached condition.

A failed social challenge once exposed a validation message as dialogue. In Groq mode a rejected request now goes through narration to describe the attempt and obstacle. The backend retains the previous summary and rolls back mechanical effects. Authored obstacles and demo turns use direct text.

A watchroom arrival was once narrated in reverse. Travel now supplies the resolved direction explicitly. A text check looks for common reverse movement phrases in the narration and summary. When it detects a reversal, it rebuilds the summary from resolved events and replaces contradictory prose with their messages. It cannot detect every paraphrase.

## Worked example

After a throw, the player may hear a clang. Whether the projectile is held, broken or on the floor comes from the outcome. A summary cannot restore a broken stool. When force fails to change the target, a local check looks for possible invented breakage in both narration and summary. It substitutes the resolved messages and preserves prior continuity on a match. This conservative wording check can miss paraphrases or catch unrelated references. It skips mixed outcomes where another object actually breaks.

## What to watch when extending it

Compare the actual narrator payload with its reply and the saved changes. Keep current actions separate from history. [Perception](perception.md) describes how previous leaks are filtered.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_memory_prompt_and_backlog
```
