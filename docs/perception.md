# Discovery and context filtering

[Handbook](README.md) · [perception.py](../perception.py) · [engine.py](../engine.py) · [interpreter.py](../interpreter.py) · [main.py](../main.py)

## Why it developed

A listening turn described a loose brick the player had supposedly touched earlier. The full environment had been sent to the narrator. Discovery now controls which scenery enters context.

## Current behaviour

This module controls player discovery and prompt visibility. [Recipient senses and detection thresholds](senses.md) are planned separately.

`explored` matches authored exploration cues against current clauses. `known_features` recovers discoveries from saved outcomes, inventory and local floor locations. Features with `visibility` set to `on_inspection` inside their discovery rule can be revealed by examining a named parent or reference. The interpreter may also propose local inspection IDs on an observation. The backend filters them against the current subject and rejects uncertain clauses. Concealed features retain their separate search cues. A feature with a discovery `wall` direction rejects searches explicitly aimed at another cardinal wall. The interpreter can resolve an explicit reference to an otherwise hidden target. The narrator receives known and newly discovered features. `clean_history` removes some old leaks.

## Worked example

Try listening, then feeling near the floor in the back left corner. The first payload should contain no brick. The second can reveal the loose mortar. After a committed discovery the feature can be retrieved again.

## What to watch when extending it

Discovery uses text patterns and persisted outcomes. It does not simulate line of sight or keep separate knowledge for every NPC. Test synonyms, negations and irrelevant sensory prompts when adding a feature.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_listening_does_not_reveal_hidden_features
```
