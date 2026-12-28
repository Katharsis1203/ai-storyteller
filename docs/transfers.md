# Giving and returning items

[Handbook](README.md) · [rules.py](../rules.py) · [inn.json](../inn.json) · [interpreter.py](../interpreter.py)

## Why it developed

A transfer to a companion needs a known current owner. Tracking only what vanished from the player's inventory could not tell the backend who could return it.

## Current behaviour

`give` verifies a registered item, player ownership and a recipient present in the location. The transfer updates ownership and inventory together. The legacy `return_sword` request specifically checks Senna's presence and possession.

## Worked example

Handing Senna a longsword leaves the ring with the player. Asking for the same sword twice fails once the player has it. Confirm an inferred pronoun when the recipient or item is uncertain.

## What to watch when extending it

The return handler is a special case. It does not give arbitrary authority to retrieve another actor's belongings. See [ownership](ownership.md) for the shared inventory invariant.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_sword_return_requires_recorded_owner
```
