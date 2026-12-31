# Relational entity registry

[Handbook](README.md) · [Storage code](../registry.py) · [Tests](../test_registry.py)

## Why it exists

Originally a mechanic had to combine the world file, inventory, object records and flags to answer a question like “what is attached to this door?” The registry gives backend code a common way to query individual entities and follow connections in either direction.

## Storage and migration

The server creates six tables in the existing SQLite database on startup. Each row belongs to a world or a save. The current cell and inn use their starting location IDs as world IDs. Within a world, authored IDs must be unique. The player and promoted objects belong to individual games.

| Shared tables | Per-save tables | Contents |
|---|---|---|
| `world_entities` | `game_entities` | Entity ID, kind and display name |
| `world_properties` | `game_properties` | One property per row with a JSON-encoded value |
| `world_relationships` | `game_relationships` | Source ID, relation and target ID, indexed in both directions |

Startup imports [cell](../world.json) and [inn](../inn.json) definitions, then builds missing game records. Changes to shared definitions take effect across existing saves on restart. World versioning remains future work.

The existing game snapshot remains authoritative for mutable state. The registry stores a queryable projection of player stats, flags, promoted objects, ownership and [physical placement](relationships.md). A successful turn updates just the changed rows in the save transaction. Writing a property directly in SQL would bypass validation and risk disagreement with the snapshot. Use the rules engine for gameplay writes.

Hard surfaces keep their local names in scene context. The starting room retains bare IDs for existing links. Additional rooms use IDs such as `chain_room:floor` in the registry, so their materials and locations can differ.

## Query example

Inside a backend read transaction with an existing cell save, use the following calls.

```python
from registry import Registry

registry = Registry(db, "cell", game_id)
registry.get_location_contents("cell")
registry.get_entity("rusted_bar")
registry.get_property("rusted_bar", "material")
registry.get_relationships("rusted_bar")
registry.incoming("door", "attached_to")
registry.incoming("player", "owned_by")
```

The authored bar is attached to the door. Once detached, both directions of that connection disappear from the merged view for that game. The shared definition stays intact. The two neighbouring bars have distinct IDs and remain attached. See the [cell design](world.md).

## Context and privacy

Raw registry queries can return undiscovered features and private NPC information. Keep these results inside the backend. The turn handler selects local content and held items, then expands public NPC details for names mentioned in the action. Local actors with decision profiles supply personality, equipment and motivation for social judgement. Private demo phrases remain outside model context. The scene still uses authored rules and descriptions. [Perception](perception.md) gates features and [memory](memory.md) merges temporary observations. Narration uses the provisional state so a transfer is visible immediately, even before the transaction commits.

This initial selection uses location, inventory and explicit names. It does not resolve pronouns, follow arbitrary chains of relationships or enforce a token budget. Turn preparation reads the active message window and discovery records. Turn commits project changed records only. Object and floor location updates are compared together because both can supply the same location edge. The UI fetches a bounded window by default and can request the archive. There is no new model call.

Run `python -m unittest -v test_registry` to check isolation, promotion, transfers, visibility, rollback and startup migration.
