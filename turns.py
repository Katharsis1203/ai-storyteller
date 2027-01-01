"""One player action. No HTTP, no open database transactions during model calls."""
import json

import experience
import player_events
import queued_turn
import situation
import zone
from attempts import Attempt, TurnRequest, claim_proposal, reserve_request, retire_proposals
from diagnostics import stage, trace_preview
from engine import ModelError, call_model, explain_saved_state, is_inspection
from force import features_for
from interpreter import interpret_action
from objects import enforce_ownership, proposed_items, reserved
from perception import explored
from registry import Registry
from rules import Resolution, describe_changes, promote_items, resolve_action, resolve_commands
from scene_context import Scene
from settings import WORLDS
from storage import SaveError, load_context, remember_discoveries, transaction


def submit(game_id, narrate, *, request=None, pending_id=None, decision=None):
    """Reserve and journal together. Only the caller builds the response snapshot."""
    inspect = request is not None and not request.queue and (request.intent == "inspect" or is_inspection(request.action))
    confirmed = None
    with transaction(write=True) as db:
        game = load_context(db, game_id, inspect=inspect)
        if pending_id:
            confirmed = claim_proposal(db, game, pending_id, decision)
            if isinstance(confirmed, str):
                if confirmed == "replay":
                    return {"request_replayed": True}
                if confirmed == "cancelled":
                    return {}
                # Commit the stale marker before reporting the conflict.
                attempt = None
            else:
                request = TurnRequest.model_validate(confirmed["request"])
                attempt = Attempt.start(db, game, request, confirmed=confirmed)
        else:
            if not inspect and reserve_request(game_id, request, db):
                return {"request_replayed": True}
            attempt = Attempt.start(db, game, request, inspect=inspect)
    if attempt is None:
        raise SaveError(409, "The save changed. This proposal is stale. Submit a new action.")
    try:
        if game["revision"] != request.revision:
            raise SaveError(409, "This save changed. Reload before continuing.")
        if inspect:
            reply = explain_saved_state(game)
            attempt.trace["inspection_reply"] = reply
            stage(attempt.trace, "Read-only stats inspection", reply)
            with transaction(write=True) as db:
                attempt.finish(db, "inspection_complete")
            return {"inspection_reply": reply}
        _play(attempt, narrate)
        return {}
    except Exception as exc:
        _fail(attempt, exc)
        raise


def _fail(attempt, exc):
    error = {"type": type(exc).__name__, "message": str(exc)}
    if isinstance(exc, SaveError):
        status = "conflict" if exc.status == 409 else "rejected"
        error["status"] = exc.status
    elif isinstance(exc, ModelError):
        status = "model_error"
    elif isinstance(exc, ValueError):
        status = "validation_error"
    else:
        status = "internal_error"
    with transaction(write=True) as db:
        attempt.finish(db, status, error=error)
    if isinstance(exc, ModelError):
        raise SaveError(502, str(exc)) from exc
    if isinstance(exc, ValueError):
        raise SaveError(422, f"Turn rejected: {exc} No changes were saved.") from exc


def _play(attempt, narrate):
    game, request, trace = attempt.game, attempt.request, attempt.trace
    before = Scene.load(attempt)
    decision = _interpret(attempt, before)
    action = decision.get("display_action", request.action)
    resolution = _resolve(game["state"], action, decision, before)
    changes = describe_changes(game["state"], resolution.state)
    trace_preview(trace, decision, resolution, changes)
    if not attempt.confirmed and decision["decision"] != "execute":
        attempt.preview(decision, changes)
        return
    stage(trace, "5. Intent decision", "Player confirmation authorizes these stored requests."
          if attempt.confirmed else "No unresolved intent or missing request fields. Proceed to resolution.")
    stage(trace, "6. Resolve backend effects",
          "The rules calculated the following changes. They remain provisional until narration and the save succeed.",
          items=[o["message"] for o in resolution.outcomes], data=changes)

    after = before.after(attempt, resolution)
    result = narrate(game["state"], game["summary"], action, trace=trace, resolution=resolution,
                     known=before.known, history=before.memory.history, scene=after.world, starting_scene=before.world,
                     memory=before.memory, view=after.view)
    event_count = len(resolution.events)
    _reconcile(result, resolution, after, trace)
    if len(resolution.events) != event_count:  # New items were promoted after the preview.
        changes = describe_changes(game["state"], resolution.state)
    trace["resolved_changes"] = changes
    _commit(attempt, before, decision, resolution, after, result, changes)


def _interpret(attempt, scene):
    if attempt.request.queue:
        return queued_turn.prepare(attempt, scene, call_model)
    if not attempt.confirmed:
        return interpret_action(attempt.request.action, attempt.game, scene.world, call_model,
                                attempt.trace, attempt.data["mode"], scene.memory, retry=attempt.retry)
    decision = attempt.confirmed["decision"]
    attempt.trace["interpretation"] = decision
    stage(attempt.trace, "2. Use player-approved interpretation",
          "Loaded the stored requests without interpreting them again.",
          data={"source_attempt": attempt.confirmed["attempt_id"]})
    stage(attempt.trace, "3. Filled request blueprints", "These are the exact requests approved by the player.",
          items=decision["request_labels"], data=decision["commands"])
    return decision


def _resolve(state, action, decision, scene):
    if decision.get("obstacles"):
        return Resolution(state, decision["obstacles"], [])
    if decision.get("narrative_only"):
        unresolved = decision["unmodelled"]
        resolution = Resolution(state, [{
            "status": "narrative_only", "unresolved_effects": unresolved,
            "message": "The attempt has no lasting effect." if unresolved else "No mechanical changes.",
        }], [])
    elif decision["commands"] is None:
        resolution = resolve_action(state, action, scene.world)
    else:
        resolution = resolve_commands(state, decision["commands"], scene.world,
                                      decision.get("consequence_proposals"), decision.get("modifier_proposals"), action,
                                      request_evidence=decision.get("request_evidence"),
                                      action_texts=decision.get("action_texts"))
    if decision.get("source") == "story direction" and resolution.events:
        outcome = resolution.outcomes[0]
        outcome["message"] = outcome["discretionary"] = outcome["command"]["intent"]
        resolution.events[0]["message"] = outcome["message"]
    elif not decision.get("unmodelled") and not any(o["status"] == "blocked" for o in resolution.outcomes):
        _discover(scene, resolution, decision.get("inspection_text", action), decision)
    return resolution


def _discover(scene, resolution, action, decision):
    found = explored(scene.world, action, decision.get("discoveries", ()))
    for event in resolution.events:
        command = event["command"]
        target = command.get("source") if command["type"] == "extract" else command.get("target")
        if command["type"] in ("apply_force", "pickup", "throw", "extract") and target in scene.world.get("features", {}):
            found.add(target)
    new = sorted(found - scene.known)
    if new:
        first = resolution.outcomes[0]
        first["discoveries"] = new
        features = features_for(scene.world, resolution.state)
        details = [features[k]["touch"] for k in new if features.get(k, {}).get("touch")]
        if details and all(event["command"]["type"] == "observe" for event in resolution.events):
            first["message"] = first["discretionary"] = " ".join(details)
    if sensory := decision.get("sensory"):
        resolution.outcomes[0].update(message=sensory, discretionary=sensory, status="sensory")


def _reconcile(result, resolution, scene, trace):
    """Optional narrative details are proposals. A resolved exchange cannot happen twice."""
    for key in ("scene_note", "challenge_status", "replies"):
        if value := getattr(result, key):
            resolution.outcomes[-1][key] = value
    destination = resolution.state["location"]
    queued = trace.get("interpretation", {}).get("source") == "player queue"
    if not queued and not resolution.unresolved and not resolution.extracted and not any(
            zone.decided(o) or o["status"] == "blocked" for o in resolution.outcomes):
        proposed = proposed_items(result, scene.aliases)
        if proposed:
            count = len(resolution.events)
            for item in proposed:
                if item.recipient:
                    item.recipient = scene.aliases.get(item.recipient, item.recipient)
            promote_items(resolution, proposed, result.narration, WORLDS[destination])
            stage(trace, "Item promotion", f"{len(resolution.events) - count} new items established.",
                  items=[e["message"] for e in resolution.events[count:]])
            if scene.aliases:
                remaining = situation.UPDATE_LIMIT - len(result.situation_updates)
                incidental = situation.incidental_updates(proposed, result.narration, scene.view.text(destination))
                result.situation_updates.extend(list(incidental)[:remaining])
    if resolution.state["objects"]:
        labels = {n["id"]: scene.view.text(n["name"]) for n in scene.world.get("npcs", [])}
        for field, limit in (("narration", 8000), ("summary", 1800)):
            old = getattr(result, field)
            checked = enforce_ownership(old, resolution.state, labels)
            if checked != old:
                trace["continuity_fallback"] = "Restored saved object ownership or condition."
                setattr(result, field, checked[:limit])
    trace.update(resolved_state=resolution.state, final_narration=result.narration)
    stage(trace, "7. Narration received", "The narrator described the result. The backend checked any proposed new items.",
          data={"narration": result.narration, "summary": result.summary})


def _commit(attempt, before, decision, resolution, after, result, changes):
    """The only write boundary for gameplay. A failed write rolls back all projections."""
    game, request = attempt.game, attempt.request
    game_id, revision = game["id"], request.revision + 1
    action = decision.get("display_action", request.action)
    state = resolution.state
    with transaction(write=True) as db:
        updated = db.execute("UPDATE games SET state=?,summary=?,revision=? WHERE id=? AND revision=?",
                             (json.dumps(state), result.summary, revision, game_id, request.revision))
        if updated.rowcount != 1:
            raise SaveError(409, "Another turn finished first. Reload before continuing.")
        Registry(db, before.world["initial_state"]["location"], game_id).sync(state, game["state"], changes=changes)
        db.executemany("INSERT INTO messages(game_id,role,content) VALUES (?,?,?)",
                       [(game_id, "user", action), (game_id, "assistant", result.narration)])
        db.execute("INSERT INTO turn_changes(game_id,revision,action,changes,outcomes) VALUES (?,?,?,?,?)",
                   (game_id, revision, action, json.dumps(changes), json.dumps(resolution.outcomes)))
        remember_discoveries(db, game_id, revision, resolution.outcomes)
        _save_situation(db, attempt, after, result, state)
        signals = experience.commit_encounters(db, game_id, revision, before.world, resolution, decision, result.reflections)
        player_events.record(db, game_id, revision, WORLDS[state["location"]], state,
                             changes, resolution.outcomes, signals, action)
        _append_events(db, game_id, revision, request.request_id or attempt.data["id"], resolution.events)
        retire_proposals(db, game_id, "stale" if attempt.confirmed else "superseded")
        attempt.finish(db, "committed", state=state, summary=result.summary)


def _save_situation(db, attempt, scene, result, state):
    game_id, revision = attempt.game["id"], attempt.request.revision + 1
    old = attempt.game["state"]
    promoted = state["objects"].keys() - old["objects"].keys()
    for location in {old["location"], state["location"]}:
        situation.retire_props(db, game_id, location, {k for k in promoted if state["objects"][k]["location"] == location})
    if scene.aliases and result.situation_updates:
        scene.world["_reserved_items"] = reserved(WORLDS[state["location"]])
        count = situation.apply(db, game_id, revision, result.situation_updates, scene.world["_situation"],
                                scene.aliases, scene.world, scene.visible, scene.view, state, result.narration)
        stage(attempt.trace, "Situation memory", f"{count} temporary narrative updates saved.",
              data=scene.view.project(situation.recall(db, game_id, set(scene.aliases.values()))))


def _append_events(db, game_id, revision, request_id, events):
    for sequence, event in enumerate(events):
        key = f"{game_id}:{request_id}:{sequence}"
        data = dict(event, id=key, revision=revision, request_id=request_id, sequence=sequence)
        db.execute("INSERT INTO state_events VALUES (?,?,?,?,?,?)",
                   (key, game_id, revision, request_id, sequence, json.dumps(data)))
