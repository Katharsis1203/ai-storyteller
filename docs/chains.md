# Request chains and rollback

[Handbook](README.md) · [chains.py](../chains.py) · [rules.py](../rules.py) · [force.py](../force.py) · [main.py](../main.py)

## Why it developed

The first throw handler directly called the force resolver. A reusable tree now records which action initiated each operation and how the result affected later steps.

## Current behaviour

`RequestChain.run` executes child handlers synchronously in depth-first order. The limits are six levels and 48 nodes including roots per turn. Repeated ancestor requests and duplicate siblings raise errors. A failed child discards the working state and events. Stage 4c can show the rolled-back attempt.

## Worked example

```text
throw
  release
  apply_force
    projectile_damage
    noise
  relocate (only if intact)
```

Each successful root has one ledger event containing the tree. Noise, damage and relocation are backend operations. No extra model calls are required.

## What to watch when extending it

New children should represent resolved effects, preserve ordering and avoid duplicate writes. Test the failure path and inspect the tree after a retry. See [inheritance](inheritance.md).

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_throw_chain_is_nested_saved_and_not_sent_twice
```
