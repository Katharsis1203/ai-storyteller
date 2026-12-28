# Interpreting player intent

[Handbook](README.md) · [interpreter.py](../interpreter.py) · [interpreter_prompt.txt](../interpreter_prompt.txt) · [rules.py](../rules.py)

## Why it developed

Players mixed memories, present actions and future plans in one paragraph. Matching every verb would charge for yesterday's purchases again. Exact grammar handles familiar inputs while the interpreter proposes actions for less predictable phrasing.

## Current behaviour

`interpret_action` builds a catalog for the active location. A `Candidate` includes an intent evidence span, classification, explanation and optional typed command. Recent messages can resolve references. Only current input can originate requests. [Intent matching](../intent.py) prefers the original words and can recover a unique clause from shared terms when the model paraphrases. Unrelated or tied matches require clarification. Checks for uncertainty, effort and resource use read the player's words. Optional equipment claims without current evidence are dropped. Modifiers use separate [grounding checks](discretion.md) based on the type of advantage. The trace preserves the original model proposal.

### Prompt size

The interpreter derives a compact field guide from the validation schema. The location catalog selects command families. The cell omits trade and inn quests. The inn omits the cell injury guide. Pickup, throw and force remain available even when a player starts empty-handed, since earlier actions can change the inventory. The complete Pydantic model still validates replies. When adding a command, include its catalog capability and test its presence in the generated guide.

The process backlog shows reported input and output tokens by model call when available. A partial total covers only the calls with usage data. Character counts in offline tests measure payload size, while live token counts depend on the model.

## Worked example

In 'I remember paying for the old round. I buy two beers', only the second sentence should produce a buy command. Check stage 2 for evidence and stage 3 for quantity. An omitted mention tells us nothing about whether the model considered it.

## What to watch when extending it

Test paraphrases and false positives together. A match can still be wrong when the same phrase appears twice. See [intent review](review.md) and [fallback](fallback.md).

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_historical_negated_and_hypothetical_mentions_cannot_execute
```
