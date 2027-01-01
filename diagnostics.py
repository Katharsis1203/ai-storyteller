"""Local diagnostic data. Request headers and environment files are never recorded."""
import os
import re
from datetime import datetime, timezone

APP_VERSION = "0.8.0"
SECRET_FIELDS = {"authorization", "api_key", "groq_api_key", "access_token", "refresh_token", "password"}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


_PROVIDER_KEY = re.compile(r"gsk_[A-Za-z0-9_-]{8,}")
_BEARER = re.compile(r"Bearer\s+[A-Za-z0-9._-]{8,}", re.I)


def redact(value):
    """Look up the active key once per document, even for a full debug export."""
    return _redact(value, os.getenv("GROQ_API_KEY", ""))


def _redact(value, key):
    if isinstance(value, dict):
        return {field: "[REDACTED]" if str(field).lower() in SECRET_FIELDS else _redact(item, key)
                for field, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item, key) for item in value]
    if isinstance(value, str):
        if len(key) >= 8:
            value = value.replace(key, "[REDACTED]")
        if "gsk_" in value:
            value = _PROVIDER_KEY.sub("[REDACTED]", value)
        if "bearer" in value.casefold():
            value = _BEARER.sub("Bearer [REDACTED]", value)
    return value


def _reported_tokens(call):
    counts = (call.get("response") or {}).get("usage")
    if isinstance(counts, dict):
        inputs, outputs, total = (counts.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
        if all(type(n) is int and n >= 0 for n in (inputs, outputs)):
            return inputs, outputs, inputs + outputs
        if type(total) is int and total >= 0:
            return None, None, total
    return None, None, None


def token_summary(attempts):
    """Full export only. Include unsuccessful requests, without charging reused proposals twice."""
    stages = {}
    committed = reused = reported = missing = 0
    for attempt in attempts:
        trace = attempt.get("trace", {})
        committed += attempt.get("mode") == "groq" and attempt.get("status") == "committed"
        reused += "reused_interpretation" in trace
        for call in trace.get("calls", ()):
            stage = stages.setdefault(call["stage"], dict(calls=0, missing_usage=0, total_only=0,
                                                          input_tokens=0, output_tokens=0, reported_tokens=0))
            stage["calls"] += 1
            inputs, outputs, total = _reported_tokens(call)
            if total is None:
                stage["missing_usage"] += 1
                missing += 1
                continue
            stage["reported_tokens"] += total
            reported += total
            if inputs is None:
                stage["total_only"] += 1
            else:
                stage["input_tokens"] += inputs
                stage["output_tokens"] += outputs
    for values in stages.values():
        if values["calls"] == values["missing_usage"]:
            values["reported_tokens"] = None
        if values["calls"] == values["missing_usage"] + values["total_only"]:
            values["input_tokens"] = values["output_tokens"] = None
    if stages and all(v["reported_tokens"] is None for v in stages.values()):
        reported = None
    return dict(by_stage=stages, reported_tokens=reported, calls_missing_usage=missing,
                reused_interpretations=reused, saved_live_turns=committed,
                reported_tokens_per_saved_live_turn=round(reported / committed, 1)
                if committed and reported is not None else None)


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
        inputs, outputs, tokens = _reported_tokens(call)
        if tokens is None:
            continue
        total += tokens
        detail = f" ({inputs:,} input + {outputs:,} output)" if inputs is not None else ""
        usage.append(f"{call['stage']} | {tokens:,} tokens{detail}")
    if usage:
        coverage = " (partial)" if len(usage) < len(calls) else ""
        stages.append({"title":"Model token usage", "status":"info",
                       "summary":f"{total:,} reported tokens for this attempt{coverage}.", "items":usage})
    elif calls:
        stages.append({"title":"Model token usage", "status":"info",
                       "summary":"The provider returned no usage counts for this attempt."})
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
    action = (trace.get('interpretation') or {}).get('display_action', attempt['request']['action'])
    return redact({'id':attempt['id'],'action':action,'turn':attempt.get('target_turn'),'status':status,'kind':attempt.get('kind'),'started_at':attempt.get('started_at'),'duration_ms':attempt.get('duration_ms'),'parent_attempt':attempt.get('parent_attempt'),'stages':stages})


def stage(trace, title, summary, *, items=None, data=None, status="complete"):
    record = {"title": title, "summary": summary, "status": status}
    if items:
        record["items"] = items
    if data is not None:
        record["data"] = data
    trace.setdefault("stages", []).append(record)


def trace_preview(trace, decision, resolution, changes):
    """Keep readable receipts separate from the rules that produce them."""
    receipts=[]
    for outcome in resolution.outcomes:
        receipts.append(outcome['message'])
        if assessment := outcome.get('assessment'):
            receipts.extend(assessment['circumstances'])
            receipts.append(f"Force {assessment['force']} against resistance {assessment['resistance']}")
    stage(trace,'4. Backend validation','Validated types, costs, ownership, available resources and batch rules. This is a preview until the turn commits.',items=receipts,data={'outcomes':resolution.outcomes,'preview_changes':changes})
    checks=[]
    for number, proposals in enumerate(decision.get('consequence_proposals',[]),1):
        for proposal in proposals:
            checks.append(f"Action {number} proposed {proposal['kind']}: {proposal['reason']}")
    for outcome in resolution.outcomes:
        for effect in outcome.get('consequences',[]):
            checks.append(f"Action {outcome['action_number']} · {effect['kind']} · {effect['status']} · {effect['message']}")
    stage(trace,'4a. Assess consequences','Provisional results only. The backend checks each action before saving.' if resolution.events else 'No executable action resolved. No secondary effects.',items=checks or ['No additional effects identified.'])
    reviews=[]
    for outcome in resolution.outcomes:
        if 'modifier_review' not in outcome:
            continue
        review=outcome['modifier_review']
        prefix=f"Action {outcome['action_number']}"
        if force := outcome.get("force_review"):
            reviews.append(f"{prefix} force {force['base']} {force['adjustment']:+d} = {force['final']}")
            for check in force["checks"]:
                status = "Accepted" if check["accepted"] else "Rejected"
                reviews.append(f"{prefix} force {status} | {check['evidence']} | {check['justification']} | {check['reason']}")
        for check in review['checks']:
            status='Accepted' if check['accepted'] else 'Rejected'
            reviews.append(f"{prefix} damage {status} | {check['evidence']} | {check['justification']} | {check['reason']}")
        if not review['checks']:
            reviews.append(f"{prefix} · No damage modifier proposed.")
        if review['base']:
            reviews.append(f"{prefix} · Base damage {review['base']} HP · adjustment {review['adjustment']:+d} · final damage {review['final']} HP")
    if reviews:
        stage(trace,'4b. Review modifiers','Force and damage after reviewing circumstances and resources.',items=reviews)
    if resolution.chains:
        stage(trace,'4c. Request chains',
              'Provisional execution order. Only a successful save commits the results.' if resolution.events
              else 'Rolled back. No changes from this chain were applied.')
        trace['stages'][-1]['tree']=resolution.chains
