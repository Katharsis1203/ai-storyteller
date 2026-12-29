# Current situation

[Handbook](README.md) / [Implementation](../situation.py) / [Tests](../test_situation.py)

A quiet turn once erased an accepted competition from the rolling summary. The narrator could reconstruct it from recent scene notes only until those notes aged out. The current situation keeps a small set of active facts independently of the history window.

## Lifecycle

The interpreter sees relevant entries for the starting room. The narrator sees the situation for the resolved room and may return up to four edits in its existing response. The backend applies valid edits inside the revision-checked save transaction. Look for **Situation memory** in the process backlog on turns with proposed edits. The details show the resulting local entries.

An example over successive turns

1. Add an entry using the public participants supplied in situation_entities.
2. When the turn changes hands, update the entry by its assigned integer ID.
3. When the competition ends, remove the entry.

```json
{"operation":"add","entities":["player","person_1"],"detail":"The guard accepted the duel. The guard poses next."}
```

```json
{"operation":"update","id":17,"detail":"The guard posed. The player goes next."}
```

```json
{"operation":"remove","id":17}
```

IDs in these examples are illustrative. The server resolves public actor IDs to canonical storage IDs. Only entries supplied to the narrator can be updated or removed. Updates keep existing links unless replacement entities are supplied.

## Boundaries

- Each save holds up to 64 entries. The oldest edits are evicted first. Each prompt receives up to eight relevant entries, prioritizing props named in the action and then recent edits, each with one to four linked entities and at most 160 characters of detail.
- All linked entities must be in scope. A player-only appearance can travel with the player. An activity shared with a guard disappears from the prompt on departure and can return on re-entry until removed or evicted. Link room-specific circumstances to the room.
- Entries describe public narrative context. They cannot directly modify inventory, health, access, relationships or NPC memories. Known property conflicts recognized by the existing observation parser are filtered. Other semantic contradictions still depend on the model respecting backend facts.
- Existing saves start empty. Recent notes, conversation and summaries remain available. Demo mode does not generate edits. Invalid optional entries are ignored. Rejected actions, abandoned previews and failed saves cannot write edits.

## Cost

No extra model calls. Active entries, update instructions and generated edits consume tokens. Use the process backlog for per-call token usage. Conversation windows remain unchanged pending playtesting.
