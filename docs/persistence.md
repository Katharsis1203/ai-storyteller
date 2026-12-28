# Saves, retries and the event ledger

[Handbook](README.md) · [main.py](../main.py) · [rules.py](../rules.py)

## Why it developed

Repeating a submission after a timeout could otherwise apply its effects twice. The project added request identity, revision checks and an append-only event history.

## Current behaviour

SQLite stores `games`, `messages`, `turn_changes`, `turn_requests`, `pending_actions`, `debug_attempts` and `state_events`. Six [registry tables](registry.md) hold shared definitions and per-save changes. A supplied request ID identifies one payload within one game. Reuse with different input conflicts. A successful duplicate returns the current save. An update checks the expected revision inside the save transaction.

## Worked example

The player confirms a throw, then narration fails. The stored proposal can be retried without interpreting the text again. A successful root owns its child tree. Replaying child nodes separately would double-count effects.

## What to watch when extending it

Back up the database before changing schema. `upgrade_state` fills missing fields and uses explicit history where available. Existing incorrect deductions never receive automatic refunds. Test reopening an old save and racing two submissions.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_same_request_id_commits_once_and_returns_current_save
```
