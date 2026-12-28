# Inventory, ownership and pickup

[Handbook](README.md) · [rules.py](../rules.py) · [force.py](../force.py) · [objects.py](../objects.py) · [main.py](../main.py)

## Why it developed

Pulling the bar free originally left no way to collect it. The pickup request separates detachment from possession and also supports objects retrieved after a throw.

## Current behaviour

`GameState.valid_state` requires a duplicate-free inventory exactly matching player-owned IDs. A fixture must be detached and local before pickup. Startup migrates earlier detached fixtures to [floor placements](relationships.md). Thrown objects use `floor`, while destroyed props use `broken`.

## Worked example

Try 'I pull out the loose brick and pick it up.' A successful turn records both the move to the floor and the transfer to the player. Repeating pickup cannot create a second copy. If pickup fails in a batch, earlier provisional changes roll back.

## What to watch when extending it

A dropped item currently belongs to a single scene. Before adding travel, model its floor location explicitly. See [throwing](throwing.md), [promotion](promotion.md) and [inn transfers](transfers.md).

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_pickup_and_composite_charge
```
