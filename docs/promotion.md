# Promoting narrative objects

[Handbook](README.md) · [objects.py](../objects.py) · [rules.py](../rules.py) · [main.py](../main.py)

## Why it developed

A prop mentioned only in prose could disappear from context. Promotion gives ordinary props a durable record when ownership or condition starts to matter.

## Current behaviour

`described_surface` checks a material-and-noun phrase against scene text or recent narration. Recent evidence comes from assistant messages within the last twelve messages. `player_first_mentions` guards against echoing an invented prop into existence. Eligible types are listed in `PORTABLE` and `BREAKABLE`.

## Worked example

In a scene that allows props, an oak stool can be picked up, broken against a stone pillar and replaced by a collectible wooden leg. The save records material, source, location, condition and ownership. The cell disallows newly narrated loose props.

## What to watch when extending it

The first version identifies ordinary props by noun, so two similar stools cannot be tracked independently. The English phrase checks are heuristic. Never rely on them to introduce unique rewards, exits or powers. Test ownership and rollback across a restart.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_narrated_prop_promoted_broken_and_salvaged
```
