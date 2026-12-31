# Inventory, ownership and pickup

[Handbook](README.md) · [rules.py](../rules.py) · [force.py](../force.py) · [objects.py](../objects.py) · [main.py](../main.py)

## Why it developed

Pulling the bar free originally left no way to collect it. The pickup request separates detachment from possession and also supports objects retrieved after a throw.

## Current behaviour

`GameState.valid_state` requires a duplicate-free inventory exactly matching player-owned IDs. A fixture must be detached and local before pickup. Startup migrates earlier detached fixtures to [floor placements](relationships.md). Thrown objects use `floor`, while destroyed props use `broken`.

## Worked example

Try 'I pull out the loose brick and pick it up.' A successful turn records both the move to the floor and the transfer to the player. Repeating pickup cannot create a second copy. If pickup fails in a batch, earlier provisional changes roll back.

## Gathering material from a source

Picking up a brick transfers an existing item. Scraping loose rust from a bar creates a new one. The original personal collection shortcut could only supply a configured item. The [extraction handler](../extraction.py) now accepts ordinary yields with names and materials chosen during interpretation. The result needs no entry in the world catalogue.

Try “I scrape a pinch of loose rust from the rusted bar and keep it.” One possible request is

```json
{"type":"extract","source":"rusted_bar","name":"pinch of rust flakes","material":"rust","cost":"sample"}
```

The interpreter judges plausibility in the existing turn. The source must be available locally, carried, part of the player, or established in the current room's temporary memory or recent narration. The AI can infer an unspecified ordinary material. Stored material, ownership and location constrain its choice. Naming a source in the current input alone cannot establish it.

| Source cost | Effect |
| --- | --- |
| `sample` | Leaves the source intact. An existing sample of the same material from that source blocks a second free sample under another name. |
| `wear` | Affected objects become worn, then fragile. The game saves a temporary prop when its condition changes. |
| `consume` | Requires confirmation. Uses up a held dynamic object in the same transaction as creating the yield. |

The resolver checks proposed equipment against actual inventory. Cutting needs a suitable edge. Gathering liquid requires a held vessel, with no volume or pouring simulation yet. Ordinary sampling cannot unlock a door, detach a fixture or grant a special ability.

The saved item records its source in `properties.extracted_from`. Collection includes pickup. The player can later give or throw the result. The journal, ownership and source changes commit together only after successful narration. Common personal collection phrases still have a local shortcut and use the same validation. Free-form proposals require the live interpreter.

## What to watch when extending it

Use [assign_item](../relationships.py) for transfers, collection, breakage and placement. A floor position expires on pickup. Carried promoted objects follow their owner during travel, including a moving NPC. See [throwing](throwing.md), [promotion](promotion.md) and [inn transfers](transfers.md).

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_pickup_and_composite_charge
python -m unittest -v test_extraction
```
