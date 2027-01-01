# Model integration and rate limits

[Handbook](README.md) · [engine.py](../engine.py) · [main.py](../main.py) · [.env.example](../.env.example)

## Why it developed

Live tests showed interpretation could succeed before narration exhausted the provider's token allowance. One turn can contain two requests and a failed turn can still consume tokens.

## Current behaviour

Demo mode is scripted. Groq mode normally calls the interpreter and narrator for freeform turns. Exact grammar can bypass interpretation. Backend-generated children add no model calls. `call_model` validates JSON against the relevant schema and records request metadata, usage when available and errors.

At the model boundary, [OptionalEntries](../model_input.py) treats JSON `null` as an empty list for optional consequences, modifiers and discretionary equipment details. Use this type only where omission already means an empty list. Required actions, list contents, limits and direct backend commands retain strict validation. Debug traces preserve both the raw response and the parsed result.

[Transport](../provider.py) handles timeouts, response envelopes and rate limits. [Model input](../model_input.py) validates the complete content against each stage schema. The offline [benchmark](../benchmark.py) uses synthetic replies and a temporary database.

## Queued actions in 0.8.0

[Player-built requests](interactive-actions.md) skip both interpretation stages. In live mode, an explicit physical approach adds one narrow `assess` call for the batch. The normal narrator still runs. The usage report includes both stages. Compare reported usage on successful saves, including failed submissions, before estimating savings.

## Prompt reliability in 0.7.2

The shorter prompts in 0.7.1 sometimes led to an extra interpretation and a failed narration on a simple greeting. The interpreter again receives explicit types, bounds, allowed commands and detailed action guidance. When material, condition or properties already appear in the visible facts, the interpreter can look them up by ID. The engine retains the full records for validation.

In a social command, the actor is the responding NPC. If the model puts the player in that role and identifies the only local NPC as the subject of a simple exchange, the interpreter can correct the roles before catalog validation. This correction excludes requests, decisions, disclosures, tools and attitude changes. Asking someone whether they are hungry neither gives them food nor introduces them by name.

The narrator gets guidance for the actions that actually resolved. A remembered throw in the player's text cannot trigger throw guidance. Even an empty scene can acquire new temporary details. The guide for editing old details appears only when entries exist.

The narrator must return a nonempty narration and summary. If it also echoes the summary checklist as separate fields (`timing`, `participants`, `active_agreements`, `appearance_changes`, `next_move`), the parser discards those fields. They cannot create memories or change game state. Unexpected fields still fail validation.

## Measuring the tradeoff

The fuller guides cost more input per call. Measure total reported tokens per saved live turn, including retries and failed attempts. The table below records the earlier compression experiment only. It compares the same first-turn observation using the o200k_base vocabulary. It excludes provider framing, generated responses, failures and later turns.

| Opening | Stage | Checkpoint 189f929 | 0.7.1 |
| --- | --- | ---: | ---: |
| Normal | Interpretation | 1,900 | 1,671 |
| Normal | Narration | 977 | 744 |
| Normal | Combined | 2,877 | 2,415 |
| Devoted | Interpretation | 3,016 | 2,621 |
| Devoted | Narration | 1,196 | 933 |
| Devoted | Combined | 4,212 | 3,554 |

Run `python benchmark.py` for characters. With the optional `tiktoken` package installed, run `python benchmark.py --tokens` for local token counts. The first token count may download the vocabulary. Neither mode uses Groq. To assess live play, compare [reported usage](diagnostics.md) alongside interpretation quality, retries and saved outcomes.

## Worked example

For HTTP 429 inspect the failed stage and provider response. A short token limit and a daily limit have different retry windows. Use the actual response for that attempt. A valid API key can still encounter throttling.

If narration failed after a successful interpretation, resubmit the unchanged action on the same save. A matching [retry](persistence.md) can skip the interpreter call. The process backlog shows “Reuse interpretation” when that happens.

For a pending proposal, **Confirm** uses the commands you reviewed. **Edit move** starts a fresh submission even if you keep the wording. Use it to get a new interpretation of an old proposal.

## What to watch when extending it

Keep credentials in the local environment. Test with mocked replies first. A malformed model proposal can receive one corrective interpretation. A malformed provider envelope or incomplete reply stops the attempt. Only the playtest runner retries short throttles, up to twice per affected stage. A daily limit overrides a short retry header. [Diagnostics](diagnostics.md) explains what a debug export contains.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_narration_failure_after_interpretation_keeps_state_and_trace
```
