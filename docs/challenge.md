# Challenge letter and quest flags

[Handbook](README.md) · [rules.py](../rules.py) · [inn.json](../inn.json)

## Why it developed

Receiving a letter and accepting a duel are separate decisions. Early mixed-action prompts explicitly drew this distinction, so delivery and acceptance have separate flags.

## Current behaviour

Taking the letter requires the messenger to hold it and be present. Delivery transfers the item and sets `challenge_delivered`. Reading requires possession and changes no tracked value. Acceptance sets `challenge_accepted` once and can first perform a valid delivery if required.

## Worked example

Take the letter, read it, then inspect the flags before accepting. Repeating the delivery cannot create a second copy. A sentence denying acceptance should never generate an acceptance request.

## What to watch when extending it

The inn has this specific quest fixture. General quest completion and off-screen duel simulation are outside its scope. Test a negated intention and a repeated action separately.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_accept_challenge_has_one_registered_flag_transition
```
