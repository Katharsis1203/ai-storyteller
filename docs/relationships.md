# Physical relationships and shared object traits

[Handbook](README.md) ? [Placement code](../relationships.py) ? [Tests](../test_relationships.py)

## Why this exists

A resisted pull was narrated as a fracture, then the player could not collect the supposed fragment. Previously each fixture also generated a permanent flag. The game now records where something is and tells the narrator which relationships actually changed.

## Add an object

Give the object an ID and display name in the world items. Add a feature for its attachment, inspection or interaction rules. This example uses existing force rules and requires no object-specific Python.

```json
{
  "attached_to": "wall",
  "discretionary": ["The tip curves inward."],
  "attachment": {
    "location": "cell",
    "material": "iron",
    "condition": "partly_withdrawn",
    "methods": ["pull"],
    "resists": "The hook stays in place."
  }
}
```

Optional shared traits include `integrity` (0 to 100 when known) and `discretionary` (a list of plain-language notes). Both are available on authored features and promoted objects. Integrity describes the object. Attachment resistance still comes from the joint material and condition. Breaking a promoted object sets its integrity to zero. Generated pieces can carry notes about their origin. Only validated backend code writes lasting traits. A narrator cannot grant an item or update its condition.

## Placement over time

| Moment | Physical relationship | Saved source |
|---|---|---|
| Initially secured | attached_to wall | Shared feature |
| Pulled free | located_in cell | Floor owner and floor location |
| Collected | held_by player | Player ownership and inventory |
| Thrown | located_in destination room | New floor location |

`placement` derives one physical link from the existing indexes. SQLite uses `owned_by` for possession. The world location also serves as a lookup index for authored features. The home room alone never proves a fixture is still attached. Mechanisms may check a `blocked_by_relationship` triple. Losing the lower hinge connection enables the door mechanism regardless of who takes the pin.

On startup, recognized legacy attachment flags become floor placements in the authored room unless an existing owner already determines placement. Migration leaves turn history, revisions and previous messages intact. Old records in the ledger keep their original shape.

## Patron relationships

The optional `devoted` start seeds a player-to-patron relationship. Each target has one current relationship label in the snapshot. The registry projects it as a directed edge from the player. A mechanism may specify `requires_relationship` with a target and value. Availability and execution both check the relationship. This prototype implements the cell blessing only. It does not grant general access to locks or implement changes in devotion.

## Boundaries

A successful throw can leave its target unchanged. Each result distinguishes execution, success, changes to the target and ordered relationship transitions. See [resolution](resolution.md) and [narration](narration.md). An unrecognized physical method or new material may still require rules work.
