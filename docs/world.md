# World definitions and save boundaries

[Handbook](README.md) · [world.json](../world.json) · [inn.json](../inn.json) · [engine.py](../engine.py) · [main.py](../main.py)

## Why it developed

The inn tested ownership, payments and quests. The project then moved new games into an empty cell to isolate physical interactions and discovery. Existing inn saves retain their original location and rules.

## Current behaviour

`WORLDS` selects the scene using the saved location. New games copy the cell opening and initial state with 100 HP, zero silver and no inventory. Each world supplies authored facts. Save-specific flags, inventory, ownership and promoted objects describe changes.

## Worked example

A rusty bar can exist in the authored door while one save has it on the floor and another still has it attached. `features_for` derives the active description from that save. The public world endpoint omits hidden fixture names.

## Choosing permanent facts

Give a detail a record when forgetting it would change a decision, discovery or mechanical result. Leave incidental smells, stains and condensation to narration. The existing wall, floor and door profiles supply material resistance and validate injuries.

| Component | Gameplay reason |
|---|---|
| Rusted left bar | A corroded joint gives way at force 3. |
| Middle and right bars | Separate targets resist at 6. Neither inherits the left bar's weakness. |
| Lower hinge pin | A partly withdrawn pin can be pulled free, carried or thrown. |
| Lock | The bolt stays engaged independently of the hinge. Only the corridor side has a keyway. |

These components use the existing door as their parent. Author a fixed impact target with a surface material. Use an attachment for removable parts. Target names help bind specific requests. When the original bar has detached, an unspecified alternative defaults to the first available sibling in authored order. This selects a target without copying the previous throw's preparation.

Try feeling along the door, examining the lower hinge, then pulling the hinge pin and picking it up. The [Seven Locks walkthrough](seven-locks.md) covers the escape and the key to the neighbouring cell.

## What to watch when extending it

Use stable IDs for content referenced by saves. Changing the definition of an existing ID affects how old saves are read. Rooms share one world registry. Movement follows authored exits. Live social decisions use [contextual NPC proposals](encounters.md).

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_empty_cell_start_and_legacy_save
```
