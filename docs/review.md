# Confirmation and clarification

[Handbook](README.md) · [interpreter.py](../interpreter.py) · [main.py](../main.py) · [web/index.html](../web/index.html)

## Why it developed

A guard against replaying history also flagged clear actions containing words such as 'already'. The surrounding sentence check was narrowed when quoted evidence ended in punctuation. Review remains deliberately conservative.

## Current behaviour

`decide` produces `execute`, `confirm` or `clarify`. Missing arguments, unmatched intent and unresolved conditions need revision. A complete but uncertain action can be confirmed. A pending record holds the commands, proposals, preview and source revision.

[Intent review](../interpreter_review.py) carries each command with its evidence and proposals until the preview is built. **Revise input** is an edit. The old proposal closes on a successful replacement or explicit cancellation. A failed replacement leaves the old decision available.

## Worked example

Preparing to charge should produce no impact. If the interpreter proposes an actual charge, the review card asks whether to execute it. Confirming authorizes that attempt. Cancelling leaves gameplay unchanged. A new revision makes the old proposal stale.

## What to watch when extending it

Test cancellation, reload and duplicate confirmation. The client submits a decision against the stored proposal. Never accept replacement commands from the confirmation form.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_ambiguous_request_pauses_and_confirmation_does_not_reinterpret
```
