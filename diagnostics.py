"""Local diagnostic data. Request headers and environment files are never recorded."""
import os
import re
from datetime import datetime, timezone

APP_VERSION = "0.6.0"
SECRET_FIELDS = {"authorization", "api_key", "groq_api_key", "access_token", "refresh_token", "password"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def redact(value):
    """Scrub provider keys even if one was pasted into a player's action."""
    if isinstance(value, dict):
        return {key: "[REDACTED]" if str(key).lower() in SECRET_FIELDS else redact(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        active_key = os.getenv("GROQ_API_KEY", "")
        if len(active_key) >= 8:
            value = value.replace(active_key, "[REDACTED]")
        value = re.sub(r"gsk_[A-Za-z0-9_-]{8,}", "[REDACTED]", value)
        return re.sub(r"Bearer\s+[A-Za-z0-9._-]{8,}", "Bearer [REDACTED]", value)
    return value


def readable_attempt(attempt):
    """Observable stage records and outcomes, not private model reasoning."""
    trace=attempt.get('trace',{})
    stages=list(trace.get('stages',[]))
    if not stages:
        stages=[{'title':'Earlier diagnostic entry','summary':'This version did not capture structured stage summaries. Existing raw diagnostics remain in the export.','status':'info'}]
    calls = trace.get("calls", [])
    usage = []
    total = 0
    for call in calls:
        counts = (call.get("response") or {}).get("usage") or {}
        if "prompt_tokens" in counts and "completion_tokens" in counts:
            inputs, outputs = counts["prompt_tokens"], counts["completion_tokens"]
            total += inputs + outputs
            usage.append(f"{call['stage']} | {inputs:,} input + {outputs:,} output")
    if usage:
        coverage = " (partial)" if len(usage) < len(calls) else ""
        stages.append({"title":"Model token usage", "status":"info",
                       "summary":f"{total:,} reported tokens for this attempt{coverage}.", "items":usage})
    if attempt.get('error'):
        error_stage={'title':'Error','summary':attempt['error'].get('message','The attempt failed.'),'status':'error'}
        errors=[{'stage':call['stage'],'details':call['error']} for call in trace.get('calls',[]) if call.get('error')]
        if errors: error_stage['data']=errors
        stages.append(error_stage)
    status=attempt.get('status','pending')
    endings={
        'committed':'Turn saved. The recorded backend effects and story were committed together.',
        'awaiting_confirmation':'Waiting for confirmation. No game values or turn number changed.',
        'needs_clarification':'Waiting for a revised input. Nothing from this input was executed.',
        'cancelled':'Proposal cancelled. No effects were applied.',
        'superseded':'A revised input replaced this proposal. No effects were applied.',
        'confirmed':'This proposal was approved; its execution has a separate linked entry.',
        'inspection_complete':'Read-only stats answer; no story turn or state change.',
        'conflict':'The save changed; this attempt did not commit.',
        'stale':'The proposal became stale and cannot be executed.',
    }
    stages.append({'title':'Save / final outcome','summary':endings.get(status,'No game changes committed.' if status.endswith('error') or status=='rejected' else 'Processing has not completed.'),'status':status})
    return redact({'id':attempt['id'],'action':attempt['request']['action'],'turn':attempt.get('target_turn'),'status':status,'kind':attempt.get('kind'),'started_at':attempt.get('started_at'),'duration_ms':attempt.get('duration_ms'),'parent_attempt':attempt.get('parent_attempt'),'stages':stages})
