# Model integration and rate limits

[Handbook](README.md) · [engine.py](../engine.py) · [main.py](../main.py) · [.env.example](../.env.example)

## Why it developed

Live tests showed interpretation could succeed before narration exhausted the provider's token allowance. One turn can contain two requests and a failed turn can still consume tokens.

## Current behaviour

Demo mode is scripted. Groq mode normally calls the interpreter and narrator for freeform turns. Exact grammar can bypass interpretation. Backend-generated children add no model calls. `call_model` validates JSON against the relevant schema and records request metadata, usage when available and errors.

At the model boundary, [OptionalEntries](../model_input.py) treats JSON `null` as an empty list for optional consequences, modifiers and discretionary equipment details. Use this type only where omission already means an empty list. Required actions, list contents, limits and direct backend commands retain strict validation. Debug traces preserve both the raw response and the parsed result.

[Transport](../provider.py) handles timeouts, response envelopes and rate limits. [Model input](../model_input.py) validates the complete content against each stage schema. The offline [benchmark](../benchmark.py) uses synthetic replies and a temporary database.

## Worked example

For HTTP 429 inspect the failed stage and provider response. A short token limit and a daily limit have different retry windows. Use the actual response for that attempt. A valid API key can still encounter throttling.

## What to watch when extending it

Keep credentials in the local environment. Test with mocked replies first. A malformed model proposal can receive one corrective interpretation. A malformed provider envelope or incomplete reply stops the attempt. Only the playtest runner retries short throttles, up to twice per affected stage. A daily limit overrides a short retry header. [Diagnostics](diagnostics.md) explains what a debug export contains.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_narration_failure_after_interpretation_keeps_state_and_trace
```
