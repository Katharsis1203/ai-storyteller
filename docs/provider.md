# Model integration and rate limits

[Handbook](README.md) · [engine.py](../engine.py) · [main.py](../main.py) · [.env.example](../.env.example)

## Why it developed

Live tests showed interpretation could succeed before narration exhausted the provider's token allowance. One turn can contain two requests and a failed turn can still consume tokens.

## Current behaviour

Demo mode is scripted. Groq mode normally calls the interpreter and narrator for freeform turns. Exact grammar can bypass interpretation. Backend-generated children add no model calls. `call_model` validates JSON against the relevant schema and records request metadata, usage when available and errors.

At the model boundary, [OptionalEntries](../model_input.py) treats JSON `null` as an empty list for optional consequences, modifiers and discretionary equipment details. Use this type only where omission already means an empty list. Required actions, list contents, limits and direct backend commands retain strict validation. Debug traces preserve both the raw response and the parsed result.

[Transport](../provider.py) handles timeouts, response envelopes and rate limits. [Model input](../model_input.py) validates the complete content against each stage schema. The offline [benchmark](../benchmark.py) uses synthetic replies and a temporary database.

## Prompt efficiency in 0.7.1

The interpreter still receives the same local history and the full set of available actions. Its guide describes optional fields by omission and gives string length limits in a compact form. When an object's material, condition or properties already appear in the visible facts, the interpreter can look them up by ID. The engine retains the full records for validation.

The narrator gets instructions for the actions that actually resolved. A remembered throw in the player's text cannot trigger throw guidance. Even an empty scene can acquire new temporary details. The guide for editing old details appears only when entries exist.

The benchmark submits the same first-turn observation in both starts. These are local token counts for the message text using the o200k_base vocabulary. Provider framing, generated responses, failures and later turns are outside this measurement.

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

## What to watch when extending it

Keep credentials in the local environment. Test with mocked replies first. A malformed model proposal can receive one corrective interpretation. A malformed provider envelope or incomplete reply stops the attempt. Only the playtest runner retries short throttles, up to twice per affected stage. A daily limit overrides a short retry header. [Diagnostics](diagnostics.md) explains what a debug export contains.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_narration_failure_after_interpretation_keeps_state_and_trace
```
