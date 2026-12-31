# Promoting narrative objects

[Handbook](README.md) · [objects.py](../objects.py) · [rules.py](../rules.py) · [main.py](../main.py)

## Why it developed

A prop mentioned only in prose could disappear from context. Promotion gives ordinary props a durable record when ownership or condition starts to matter.

## From scenery to a saved object

Room purpose, explicit absences and narrative context guide the model. The cell excludes furniture. A watchroom can suggest a mug without requiring a room inventory. A player suggestion alone supplies no evidence of ownership.

For a relevant observation the narrator can include a room-linked situation update in the same response.

```json
{"operation":"add","entities":["watchroom"],"detail":"A ceramic mug rests on the desk.","prop":{"name":"mug","material":"ceramic","size":"small","condition":"sound","position":"on the desk"}}
```

The name must appear in the narration and detail. The observation can expire. Inspecting the mug or failing to break it leaves it temporary. A successful pickup, reposition or break creates a saved object and retires its temporary entry in the same transaction. Moving the mug under the desk preserves its position until pickup. The desk can stay temporary. An incidental floor proposal also uses temporary memory.

When a player searches for and takes a plausible find in one action, the interpreter can supply a pickup discovery. The backend checks the search wording, object name, portability, room exclusions and reserved identities. Plausibility and rarity still depend on model judgment.

When the player takes material from something, use [extraction](ownership.md#gathering-material-from-a-source). For example, a shirt can supply a strip of linen. Tearing it creates a persistent record for the damaged shirt as well as the strip. The narrator describes this outcome without proposing another copy.

## Deliberate gifts and placements

A warden put a wedge of cheese on the floor. The next pickup failed because no authored cheese entity existed. The narrator can now propose up to three new ordinary items in its existing response. The backend checks each independently against the prose, reserved identities and existing ownership before recording it with the turn. Item names and materials are open-ended.

```json
{"new_items":[{"name":"saffron bun","material":"bread","placement":"floor"}]}
```

A loose item belongs to the floor of the resolved room. A direct handover can use placement `player` with explicit evidence of delivery. An item has no authored powers, special access or currency value just because of its name. An unrecognised material can be carried, given or thrown without assuming a resistance value.

The game also checks for a loose object proposed as a single unknown situation link when both the situation detail and actual prose support its placement. Ordinary soft-memory entries still cannot set ownership. Unchosen replies, quoted dialogue and private NPC impressions are not placement evidence.

## Transfer requests

For existing objects, give takes an item ID, source and target. Source defaults to player for older requests. A local NPC may pass a tracked ordinary object to the player or another NPC. Floor sources reuse pickup validation. Ownership, location and actor availability are checked before committing. Special equipment and authored release mechanics retain their own rules.

```json
{"type":"give","item":"spool","source":"floor","target":"player"}
```

Accepted social gifts use the [social request](encounters.md). For turns without a resolved social choice, new gifts can still use new_items. For an NPC recipient the narrator supplies placement npc and a public recipient ID. The handover must appear in the prose. A missing proposal can be recovered from a short completed handover to the player or a deliberate placement on the floor. Recovery examines only the current narration and runs through the same eligibility and transaction checks. It never replays previous saves.

Direct contradictions about a local object's ownership or condition can be corrected in prose and summary using the resolved state. English wording patterns have limited coverage. Quoted speech may still be mistaken in-world.

## Earlier saves

A pickup can recover an object described as lying on the floor within the last six turns in this room. Blocked turns provide no evidence. Room exclusions and reserved identities still apply.

## Limits

A floor placement can describe a roll of linen as a linen roll and refer back to it with a phrase like setting it on the ground. A short pickup matches a unique local loose object. Placement evidence uses English heuristics. Unusual phrasing can still be missed. One canonical name represents one object, so distinct similar objects need distinct descriptions. For an existing item, the recorded owner must match the source. Giving items to an NPC does not automatically consume them.

See [dynamic item tests](../test_dynamic_items.py) for creation, transfer, conflicts and rollback.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_narrated_prop_promoted_broken_and_salvaged
```
