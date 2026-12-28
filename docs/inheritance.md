# Request-chain inheritance

[Handbook](README.md) · [chains.py](../chains.py) · [force.py](../force.py) · [web/index.html](../web/index.html)

## Why it developed

An ordinary throw could accidentally gain another point when the impact handler treated its projectile as a held striking tool. The parent now computes force once.

## Current behaviour

`publish` stores a copy of a backend value on the active node. `inherit` walks upward to the nearest ancestor offering that name. It returns a copy and records the source node ID. Republishing the same key on one node is rejected.

## Worked example

A normal throw publishes 2. A maximum-effort throw publishes 3. Impact and projectile damage both read that force. An ordinary thrown wooden stool survives a collision with iron at 2. At 3 it meets the wood threshold and can break.

## What to watch when extending it

An intermediate node can publish its own value for descendants without affecting siblings. An unrelated root cannot read a previous root. Only force currently uses this mechanism. Look for the source number in stage 4c.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_chain_inheritance_is_scoped_to_ancestors
```
