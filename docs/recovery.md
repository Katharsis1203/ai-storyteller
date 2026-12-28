# Recovery and finite resources

[Handbook](README.md) · [rules.py](../rules.py) · [inn.json](../inn.json)

## Why it developed

The tavern tests needed a way to distinguish a remembered treatment from consuming an actual resource. One leaf with an ownership record makes repeat use observable.

## Current behaviour

The leaf restores up to 2 HP if the player owns it or Elara holds it and is present. Consumption changes its owner to `consumed`. Rest by the hearth restores up to 5 HP. Neither can exceed maximum health or revive a character at zero.

## Worked example

A kettle burn reduces 100 HP to 95. The leaf brings it to 97. A later hearth rest reaches 100. At full health a leaf attempt cannot waste the item.

## What to watch when extending it

Both recovery paths belong to the inn. Rest has no simulated duration or fatigue cost. Check caps, presence and resource ownership when adding another treatment.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_healing_leaf_is_a_finite_consumed_resource
```
