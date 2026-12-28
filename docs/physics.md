# Material references and physical contact

[Handbook](README.md) · [force.py](../force.py) · [objects.py](../objects.py) · [consequences.py](../consequences.py)

## Why it developed

Striking a normal iron door initially failed because only detachable fixtures could receive force. Shared surface profiles now cover ordinary architecture and grounded prose descriptions.

## Current behaviour

The resolver checks registered fixtures, hard surfaces, saved objects and eligible descriptions. Material families map to resistance values.

| Material | Resistance |
|---|---:|
| Wood | 3 |
| Brick | 4 |
| Iron | 6 |
| Stone | 7 |

## Worked example

A full-strength punch against stone has force 3. The wall resists at 7, but the collision can still cost 3 HP. A tool strike can produce a clang without the direct hand injury. Values are game balance constants.

## What to watch when extending it

Material aliases are in `MATERIAL_WORDS`. A hard surface does not automatically become breakable. See [force](force.md) for resistance adjustments and [promotion](promotion.md) for persistent damage.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_authored_prose_surface_and_override_precedence
```
