# Saves, retries and the event ledger

[Handbook](README.md) · [main.py](../main.py) · [rules.py](../rules.py)

## Why it developed

Repeating a submission after a timeout could otherwise apply its effects twice. The project added request identity, revision checks and an append-only event history.

## Current behaviour

SQLite stores `games`, `messages`, `turn_changes`, `turn_requests`, `pending_actions`, `debug_attempts` and `state_events`. Six [registry tables](registry.md) hold shared definitions and per-save changes. A supplied request ID identifies one payload within one game. Reuse with different input conflicts. A successful duplicate returns the current save. An update checks the expected revision inside the save transaction.

[Storage](../storage.py) creates a per-save discovery index once from existing turn outcomes and an index for the last health change. New discoveries are written with the turn. [Attempts](../attempts.py) reserves a request and records its initial diagnostic together. A failed revised action leaves the old proposal intact. Full debug exports read save, attempts and events in one snapshot. See [pipeline tests](../test_pipeline.py).

## Worked example

The player confirms a throw, then narration fails. The stored proposal can be retried without interpreting the text again. A successful root owns its child tree. Replaying child nodes separately would double-count effects.

For ordinary turns, `narration_retries` keeps at most one validated interpreter proposal per save after a narration failure. A retry must match the save revision, model, app and rules versions, and the full rebuilt interpreter prompt including player text. This works across page refreshes. Changing the request ID does not grant a second effect.

The game checks the proposal schema, catalogue and intent again and resolves all effects against the current save. A cache miss falls back to normal interpretation. Failed interpretation, redacted evidence, inspections and pending confirmations do not create a retry entry. A successful turn clears the row in the save transaction. The cache contains no provisional game state.

## What to watch when extending it

Back up the database before changing schema. `upgrade_state` fills missing fields and uses explicit history where available. Existing incorrect deductions never receive automatic refunds. Test reopening an old save and racing two submissions.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_same_request_id_commits_once_and_returns_current_save
```
