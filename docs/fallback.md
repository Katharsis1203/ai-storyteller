# Narrative fallback and unavailable actions

[Handbook](README.md) · [interpreter.py](../interpreter.py) · [main.py](../main.py) · [narrator_prompt.txt](../narrator_prompt.txt) · [perception.py](../perception.py)

## Why it developed

Trying to sit on a missing chair once produced a revision request. Ringing iron bars was treated as a request to destroy them. These cases led to separate paths for an absent target, temporary sensory feedback and lasting mechanical effects.

## Current behaviour

A clear attempt against an established absence can return a blocked in-world result. Ordinary gestures can take the `narrative_only` path. A clear unsupported attempt alone can be narrated without granting success. A mixture of unsupported hard effects and executable requests pauses for revision.

## Worked example

In the current engine, “I scream” can produce a narrated echo with no registered sound. The [proposed consequence assessment](events.md) would let a completed gesture emit an event even when it has no dedicated command.

Whistling can echo. Conjuring a key cannot add it to inventory. A scripted contact sound requires a matching held object. A story-only turn advances the revision and can record legitimate discoveries without creating a mechanical event.

## What to watch when extending it

Check stages 3a and 4. Prefer an existing mechanic when a tracked effect is intended. Add a new blueprint only when the backend needs a distinct operation.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_narrative_fallback_preserves_state_and_records_the_turn
```

## Checking for overlooked interactions

The interpreter once treated two requests for divine help as flavour even though the local catalogue included a prayer enabled by devotion. The backend received no request, so it never evaluated the relationship.

In Groq mode the first pass now checks current actions against local interactions. If it returns only unconditional flavour or no actions and requests no clarification, the server checks available mechanisms in the current room. A relationship target mentioned by ID words, or a leading word from a name or alias plus another relevant word, can shortlist an interaction. This filter can miss synonyms.

Only a nonempty shortlist costs an extra model call. The relevance stage receives the current text and shortlisted names and IDs. It can select a single interaction or return null. The server discards IDs outside the shortlist. A selected interaction goes through normal evidence checks and backend resolution. Quoting a known formula alongside the action verb does not by itself require confirmation. Movement still requires its own request.

Historical, hypothetical and negated classifications skip the review. The review cannot add a tool, repair mixed turns or recover other command types. In the process log, compare the original interpret response, the optional relevance response and the final request.
