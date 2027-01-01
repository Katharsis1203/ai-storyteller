"""Idempotent submissions, previews, and the diagnostic lifecycle for one attempt."""
import json
import os
import time
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from diagnostics import APP_VERSION, redact, stage, utc_now
from settings import mode
from storage import SaveError, require_revision, transaction


class PlayerAction(BaseModel):
    """Only inputs to a public blueprint. Never accept a raw rules command."""
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    type: str = Field(min_length=1, max_length=32)
    fields: dict[Annotated[str, Field(max_length=32)], Annotated[str, Field(max_length=400)]] = Field(
        default_factory=dict, max_length=8)


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    action: str = Field(default="", max_length=2000)
    queue: list[PlayerAction] = Field(default_factory=list, max_length=6)
    revision: int = Field(ge=0)
    intent: Literal["story", "inspect"] = "story"
    playtest: bool = False
    request_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,80}$")

    @model_validator(mode="after")
    def check_move(self):
        if not self.queue and not self.action:
            raise ValueError("Write a move or queue an action.")
        if self.queue and self.intent != "story":
            raise ValueError("Inspection cannot include actions.")
        return self


def save_attempt(db, data):
    db.execute("""INSERT INTO debug_attempts(id,game_id,started_at,data) VALUES (?,?,?,?)
                  ON CONFLICT(id) DO UPDATE SET data=excluded.data""",
               (data["id"], data["game_id"], data["started_at"], json.dumps(redact(data))))


def _request_status(db, game_id, request_id, status):
    if request_id:
        db.execute("""UPDATE turn_requests SET status=?
                      WHERE game_id=? AND request_id=? AND status!='committed'""",
                   (status, game_id, request_id))


def reserve_request(game_id, request, db=None):
    """Return True for a replay. Reserve retries only for failed attempts."""
    if not request.request_id:
        return False
    if db is None:
        with transaction(write=True) as connection:
            return reserve_request(game_id, request, connection)
    key = (game_id, request.request_id)
    payload = json.dumps(request.model_dump(), sort_keys=True)
    old = db.execute("SELECT payload,status FROM turn_requests WHERE game_id=? AND request_id=?", key).fetchone()
    if not old:
        db.execute("INSERT INTO turn_requests VALUES (?,?,?,'pending')", (*key, payload))
        return False
    # Older clients did not send fields which now have defaults (e.g. playtest).
    if TurnRequest.model_validate_json(old["payload"]) != request:
        raise SaveError(409, "That request ID belongs to a different action. Use a new request ID.")
    if old["status"] in {"committed", "awaiting_confirmation", "needs_clarification"}:
        return True
    if old["status"] == "cancelled":
        raise SaveError(409, "This proposal was cancelled or replaced. Submit a new action.")
    if old["status"] != "failed":
        raise SaveError(409, "This action is already being processed. Wait, then reload the save.")
    _request_status(db, *key, "pending")
    return False


def _close(db, game_id, payload, status, execution=None):
    """Keep the source diagnostic, proposal and original request in sync."""
    db.execute("UPDATE pending_actions SET status=? WHERE id=? AND game_id=?",
               ("committed" if status == "confirmed" else status, payload["pending_id"], game_id))
    if status != "confirmed":
        _request_status(db, game_id, payload["request"].get("request_id"), "cancelled")
    source = db.execute("SELECT data FROM debug_attempts WHERE id=? AND game_id=?",
                        (payload["attempt_id"], game_id)).fetchone()
    if source:
        original = json.loads(source["data"])
        original["status"] = status
        message = {
            "confirmed": "The approved execution is linked in the backlog.",
            "cancelled": "The player cancelled the proposal. No game values changed.",
            "stale": "The save changed before the proposal could commit.",
            "superseded": "A revised input replaced this proposal. No pending effects were applied.",
        }[status]
        stage(original["trace"], "Player confirmation" if execution else "Proposal closed",
              message, status=status, data={"execution_attempt": execution} if execution else None)
        save_attempt(db, original)


def retire_proposals(db, game_id, status):
    rows = db.execute("""SELECT id,payload FROM pending_actions WHERE game_id=?
                         AND status IN ('awaiting_confirmation','needs_clarification')""", (game_id,))
    for key, raw in rows.fetchall():
        _close(db, game_id, dict(json.loads(raw), pending_id=key), status)


def claim_proposal(db, game, pending_id, decision):
    """Return a stored interpretation or a terminal status. Caller owns the write lock."""
    row = db.execute("SELECT * FROM pending_actions WHERE id=? AND game_id=?",
                     (pending_id, game["id"])).fetchone()
    if not row:
        raise SaveError(404, "Pending action not found.")
    status = row["status"]
    if status == "committed" and decision == "confirm":
        return "replay"
    if status == "cancelled" and decision == "cancel":
        return "cancelled"
    if status not in ("awaiting_confirmation", "needs_clarification"):
        raise SaveError(409, "This proposal is closed or already being processed.")
    payload = dict(json.loads(row["payload"]), pending_id=pending_id)
    if decision == "cancel":
        _close(db, game["id"], payload, "cancelled")
        return "cancelled"
    if status != "awaiting_confirmation":
        raise SaveError(409, "This proposal needs revision before it can be confirmed.")
    if row["revision"] != game["revision"]:
        _close(db, game["id"], payload, "stale")
        return "stale"
    db.execute("UPDATE pending_actions SET status='processing' WHERE id=?", (pending_id,))
    return payload


@dataclass
class Attempt:
    game: dict
    request: TurnRequest
    confirmed: dict | None
    data: dict
    started: float
    retry: dict | None = None

    @property
    def trace(self):
        return self.data["trace"]

    @classmethod
    def start(cls, db, game, request, *, inspect=False, confirmed=None):
        kind = "inspection" if inspect else "confirmation" if confirmed else "story"
        data = {
            "id": str(uuid4()), "game_id": game["id"], "app_version": APP_VERSION,
            "mode": mode(), "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b") if mode() == "groq" else None,
            "started_at": utc_now(), "status": "pending", "kind": kind,
            "requested_revision": request.revision, "target_turn": None if inspect else request.revision + 1,
            "request": request.model_dump(), "state_before": game["state"],
            "summary_before": game["summary"], "trace": {"playtest": True} if request.playtest else {},
        }
        if confirmed:
            data["parent_attempt"] = confirmed["attempt_id"]
        stage(data["trace"], "1. Read current input", request.action,
              data={"revision": request.revision, "actor": "player", "kind": kind})
        save_attempt(db, data)
        retry = None
        if kind == "story" and data["mode"] == "groq":
            row = db.execute("""SELECT prompt_id,attempt_id,proposal FROM narration_retries
                                WHERE game_id=? AND revision=? AND model=?""",
                             (game["id"], request.revision, data["model"])).fetchone()
            if row:
                retry = dict(row)
        return cls(game, request, confirmed, data, time.monotonic(), retry)

    def _remember_interpretation(self, db):
        """Keep at most one proposal per save. Never cache a decision or a state patch."""
        calls = self.trace.get("calls", ())
        decision = self.trace.get("interpretation", {})
        if (self.data["kind"] != "story" or not calls or calls[-1]["stage"] != "narrate"
                or decision.get("source") != "ai" or decision["decision"] != "execute"
                or "reused_interpretation" in self.trace):
            return
        proposal = decision["interpretation"]
        if redact(proposal) != proposal:
            return
        # Another turn may already have advanced this save while the call was in flight.
        db.execute("""INSERT OR REPLACE INTO narration_retries
                      (game_id,revision,model,prompt_id,attempt_id,proposal)
                      SELECT id,revision,?,?,?,? FROM games WHERE id=? AND revision=?""",
                   (self.data["model"], self.trace["prompt_id"], self.data["id"],
                    json.dumps(proposal), self.game["id"], self.request.revision))

    def preview(self, decision, changes):
        status = "needs_clarification" if decision["decision"] == "clarify" else "awaiting_confirmation"
        payload = {
            "request": self.data["request"], "attempt_id": self.data["id"],
            "source_input": self.request.action, "decision": decision, "preview_changes": changes,
            **{key: decision[key] for key in ("commands", "request_labels", "question")},
        }
        stage(self.trace, "5. Intent decision", decision["question"] or "Please confirm these proposed actions.",
              status=status)
        with transaction(write=True) as db:
            require_revision(db, self.game["id"], self.request.revision)
            retire_proposals(db, self.game["id"], "superseded")
            db.execute("INSERT INTO pending_actions VALUES (?,?,?,?,?,?)",
                       (str(uuid4()), self.game["id"], self.request.revision, status, utc_now(), json.dumps(payload)))
            self.finish(db, status)

    def finish(self, db, status, *, state=None, summary=None, error=None):
        self.data.update(status=status, finished_at=utc_now(),
                         duration_ms=round((time.monotonic() - self.started) * 1000),
                         state_after=self.game["state"] if state is None else state,
                         summary_after=self.game["summary"] if summary is None else summary)
        if error:
            self.data["error"] = error
        save_attempt(db, self.data)
        if self.data["kind"] == "inspection":
            return
        game_id = self.game["id"]
        if status == "model_error":
            self._remember_interpretation(db)
        elif status == "committed":
            db.execute("DELETE FROM narration_retries WHERE game_id=?", (game_id,))
        if self.confirmed:
            if status in ("committed", "conflict"):
                _close(db, game_id, self.confirmed, "confirmed" if status == "committed" else "stale",
                       self.data["id"])
            else:
                # A concurrent turn may have won while this provider call was in flight.
                revision = db.execute("SELECT revision FROM games WHERE id=?", (game_id,)).fetchone()[0]
                if revision != self.request.revision:
                    _close(db, game_id, self.confirmed, "stale", self.data["id"])
                    return
                db.execute("UPDATE pending_actions SET status='awaiting_confirmation' WHERE id=?",
                           (self.confirmed["pending_id"],))
                status = "awaiting_confirmation"
        if status not in {"committed", "awaiting_confirmation", "needs_clarification"}:
            status = "failed"
        _request_status(db, game_id, self.request.request_id, status)
