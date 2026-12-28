# Throwing and projectile damage

[Handbook](README.md) · [force.py](../force.py) · [chains.py](../chains.py) · [rules.py](../rules.py)

## Why it developed

The narrator described a brick landing on the floor while inventory still listed it as held. A strike retained the tool, so throwing became a distinct primary request.

## Current behaviour

A targeted throw validates ownership, releases the projectile, applies force, checks breakage and lands surviving objects. `in_flight` is provisional. An untargeted throw skips contact. The backend rejects any unresolved projectile at the end of the action.

## Worked example

Try 'I throw the loose brick at the cell door.' The brick leaves inventory even if the door holds. A promoted wooden stool thrown hard enough against iron can break and yield a leg. It cannot also land intact.

## What to watch when extending it

The system has no trajectory, range or accuracy simulation. Projectile breakage currently checks promoted objects. See [request chains](chains.md) and [inheritance](inheritance.md).

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_throw_releases_held_item_and_pickup_restores_it
```
