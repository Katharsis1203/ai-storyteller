# Process backlog and debugging

[Handbook](README.md) · [diagnostics.py](../diagnostics.py) · [main.py](../main.py) · [web/index.html](../web/index.html)

## Why it developed

Reading the story alone could not distinguish a bad interpretation from a bad summary or an actual double deduction. Attempt records now keep those questions separate.

## Current behaviour

Stages 1–3 show input, interpretation and arguments. Stage 3a describes fallback. Stage 4 previews validation, 4a evaluates consequences, 4b reviews damage and 4c shows the request tree. Stages 5–7 cover intent, resolution and narration. The final status identifies whether anything committed. Branches can omit stages.

## Worked example

Start with the saved turn number and final status. Compare the requested action with the evidence, then compare the saved delta with the narration. A proposal and its confirmed execution can both show a preview of the same effect.

## What to watch when extending it

Readable text and detailed JSON exports serve different audiences. JSON can contain story text, prompts, private world details and provider replies. Redaction targets credentials. Review exports before sharing. Reported model explanations are observable outputs, not private reasoning.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_readable_backlog_export_has_stages_requests_and_no_key
```
