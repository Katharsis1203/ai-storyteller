# Narration and continuity

[Handbook](README.md) · [engine.py](../engine.py) · [prompt.txt](../prompt.txt) · [narrator_prompt.txt](../narrator_prompt.txt)

## Why it developed

A childhood memory once elicited a repeat of a purchase, injury and transfer. The saved values were correct. The narrator had several overlapping copies of history, so its input was simplified.

## Current behaviour

`generate_turn` supplies filtered world data, a filtered continuity summary and optional scene notes, current backend results and the player's exact action last. `NarratedTurn` allows narration up to 8,000 characters and a replacement summary up to 1,800 characters. Extra fields fail validation.

A request to Vesper once produced a whispered vow the player never spoke. The narrator also described the door as open before the appeal. The new projection separates player input from mechanical events. A stationary turn starts with the current room. Travel supplies a departure description and marks the destination as the arrival scene.

In `action_outcomes`, each mechanism or move supplies ordered `events`. Each event has a kind and result. Optional fields identify the subject, cause and sensory flavor. The first appeal produces three events in order. Vesper answers, the bolt slides back and the door opens. A repeat produces one unchanged event. The player supplies the words and delivery. Neither the offline receipt nor the live event list invents them.

The backend renders short receipts for the interface and offline play. The live narrator receives the event list in their place. Other requests retain their ordered deltas, consequences and validated results. The `continuity` section leaves out fields already covered by deltas. Final entity facts remain available. Full snapshots and aggregate changes stay in the process log. Known Surroundings is still computed separately from the saved state.

When adding a mechanism, define the public events alongside the flag in world.json. Include only visible effects. Support, tool use and travel are resolved at runtime. Older worlds with a single success string still work. No migration or additional model call is needed.

A failed social challenge once exposed a validation message as dialogue. In Groq mode a rejected request now goes through narration to describe the attempt and obstacle. The backend retains the previous summary and rolls back mechanical effects. Authored obstacles and demo turns use direct text.

A watchroom arrival was once narrated in reverse. Travel now supplies the resolved direction explicitly. A text check looks for common reverse movement phrases in the narration and summary. When it detects a reversal, it rebuilds the summary from resolved events and replaces contradictory prose with their messages. It cannot detect every paraphrase.

## Remembering an ongoing scene

A warden accepted a contest, then a quiet turn replaced the agreement with a list of unchanged equipment. The narrator now receives up to six recent committed observations from the current room when NPCs are present. New replies can supply a short public scene_note. Older saves and replies without a usable note fall back to excerpts of actual narration. Notes are stored with outcomes, capped at 240 characters each and filtered against current facts. Travel ends the window. Rejected attempts and unchosen reaction buttons are excluded.

These observations are soft context. They cannot change ownership, grant access, or establish that every nearby NPC witnessed an event. Individual long-term memories remain separate. The summary prompt asks for active agreements, who acted, and whose move is next. A settled challenge_status suppresses further direction buttons for that exchange. Explicit decisions in the summary can supply a missing status.

[The narration plan](../narration_prompt.py) selects descriptive fields, removes repeated consequences and requests optional replies only where useful. Its scope controls which edits are accepted. A contradictory summary can be replaced while retaining accurate prose. [Scripted demo narration](../demo_narration.py) is separate.

## Worked example

After a throw, the player may hear a clang. Whether the projectile is held, broken or on the floor comes from the outcome. A summary cannot restore a broken stool. When force fails to change the target, a local check looks for possible invented breakage in both narration and summary. It substitutes the resolved messages and preserves prior continuity on a match. This conservative wording check can miss paraphrases or catch unrelated references. It skips mixed outcomes where another object actually breaks.

## What to watch when extending it

Compare the actual narrator payload with its reply and the saved changes. Keep current actions separate from history. [Perception](perception.md) describes how previous leaks are filtered.

## Summary compatibility

The narrator normally returns a summary string. If the model wraps it in an object, the parser takes the first usable string from summary, text or scene_note. Nested scene notes, situation updates, challenge status and replies pass through normal validation when the top-level field is absent. Other nested fields, including item proposals, are ignored. A wrapper without valid summary text still fails validation. No additional model request is needed.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_memory_prompt_and_backlog
```
