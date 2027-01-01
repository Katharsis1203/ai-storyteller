"""Offline cross-layer checks for the API, save projections and provider boundary."""
import copy
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import engine
import experience
import interpreter
import main
import registry
import test_registry
from game_views import RECENT_ATTEMPTS, RECENT_TURNS
from memory import local_history, local_state
from model_input import InvalidModelOutput, ModelError, parse_response
from narration_prompt import narration_context
from rules import describe_changes


class PipelineTests(unittest.TestCase):
    setUp = test_registry.RegistryTests.setUp

    @property
    def base(self):
        return "/api/games/" + self.game["id"]

    def play(self, action, revision, request_id=None, *, recent=True):
        return self.client.post(self.base + "/turn" + ("?recent=true" if recent else ""), json={
            "revision": revision, "action": action, "request_id": request_id,
        })

    def test_reversed_listener_and_summary_checklist_complete_one_exchange(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        action = '"Hey big guy, hungry?" I ask the talking rat.'
        proposal = dict(actions=[dict(
            label="Ask about hunger", evidence=action, classification="explicit",
            explanation="The player addresses a greeting and question to the rat.",
            command=dict(type="social", actor="player", response="speak", subject="pipkin",
                         player_intent="Ask the rat if it is hungry.", disclosures=[], request=None))])
        reply = dict(narration='The rat squeaks, "Always. A fine crumb would do wonders."',
                     summary="Pipkin would welcome a crumb.", timing="now", participants=["player", "pipkin"],
                     active_agreements=[], appearance_changes=[], next_move="player",
                     scene_note="Pipkin confirms its hunger.", reflections={"1": {"trust": 1}})
        responses = [httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"),
                     json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(v)}}]})
                     for v in (proposal, reply)]
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=responses) as post:
            result = self.play(action, 0, "ask")
        self.assertEqual(result.status_code, 200, result.text[:200])
        self.assertEqual(post.call_count, 2)
        game = result.json()
        self.assertIsNone(game["pending_action"])
        self.assertEqual(game["revision"], 1)
        self.assertEqual(game["messages"][-1]["content"], reply["narration"])
        self.assertEqual(game["state"], self.game["state"])
        self.assertNotIn("pipkin", json.dumps(game).lower())
        actors = registry.Registry(self.db, "cell", game["id"])
        self.assertFalse(actors.get_property("pipkin", "acquainted"))
        self.assertEqual(experience.recall(self.db, game["id"], "pipkin")["trust"], 1)
        self.assertNotIn("next_move", game["summary"])

    def test_social_review_with_echoed_input_key_commits_once(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        action = '"Hey big guy, hungry?" I ask the talking rat.'
        proposal = dict(actions=[dict(
            label="Ask about hunger", evidence=action, classification="explicit",
            explanation="A question to the rat",
            command=dict(type="social", actor="pipkin", response="speak",
                         player_intent="Ask if the rat is hungry"))])
        reply = dict(narration="The rat nods.", summary="The rat is hungry.",
                     review_actions={"1": {"respect": 1}, "2": {"trust": 5, "significance": 5}})
        responses = [httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"),
                     json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(v)}}]})
                     for v in (proposal, reply)]
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=responses) as post:
            saved = self.play(action, 0, "rat").json()
            self.assertEqual(saved["revision"], 1)
            self.assertEqual(saved["messages"][-1]["content"], reply["narration"])
            self.assertEqual(saved["state"]["inventory"], [])
            self.assertTrue(self.play(action, 0, "rat").json()["request_replayed"])
        self.assertEqual(post.call_count, 2)
        prompts = [call.kwargs["json"]["messages"][0]["content"] for call in post.call_args_list]
        self.assertIn("whose needs", prompts[0])
        self.assertIn('top-level "reflections"', prompts[1])
        view = experience.recall(self.db, self.game["id"], "pipkin")
        self.assertEqual((view["respect"], view["trust"], view["familiarity"]), (1, 0, 1))

    def test_window_and_full_history_share_discoveries_inspection_and_replay(self):
        total = RECENT_TURNS + 3
        actions = ["I examine the lower hinge.", "Stub my toe"] + ["Wait"] * (total - 2)
        for revision, action in enumerate(actions):
            result = self.play(action, revision, str(revision))
            self.assertEqual(result.status_code, 200, result.text[:150])
        recent = result.json()
        full = self.client.get(self.base).json()
        self.assertEqual(len(full["messages"]), 2 * total + 1)
        self.assertEqual(len(full["backlog"]), total)
        self.assertTrue(recent["has_older_history"])
        self.assertEqual(recent["messages"], full["messages"][-2 * RECENT_TURNS:])
        self.assertEqual(recent["messages"][0]["role"], "user")
        self.assertEqual(recent["change_log"], full["change_log"][-RECENT_TURNS:])
        self.assertEqual(recent["backlog"], full["backlog"][-RECENT_ATTEMPTS:])
        self.assertEqual(recent["surroundings"], full["surroundings"])
        self.assertIn("hinge_pin", main.turn_context(self.game["id"])["discoveries"])
        stats = self.play("OOC: why my hp?", total).json()
        self.assertIn("100 -> 99", stats["inspection_reply"])
        self.assertEqual(stats["revision"], total)
        replay = self.play(actions[0], 0, "0").json()
        self.assertTrue(replay["request_replayed"])
        self.assertEqual(replay["revision"], total)
        self.assertIn(actions[0], self.client.get(self.base + "/backlog.txt").text)

    def test_discovery_migration_is_repeatable(self):
        game = self.play("I examine the lower hinge.", 0).json()
        with self.db:
            self.db.execute("DROP TABLE game_discoveries")
        for _ in range(2):
            with TestClient(main.app):
                self.assertEqual(main.read_game(self.game["id"]), game)
                rows = self.db.execute("SELECT entity,first_revision FROM game_discoveries").fetchall()
                self.assertEqual([tuple(r) for r in rows], [("hinge_pin", 1)])

    def test_final_write_failure_rolls_back_discovery_and_permits_retry(self):
        with self.db:
            self.db.execute("""CREATE TRIGGER reject_commit BEFORE UPDATE ON debug_attempts
                WHEN json_extract(NEW.data,'$.status')='committed'
                BEGIN SELECT RAISE(ABORT,'late failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.play("I examine the lower hinge.", 0, "retry")
        self.assertEqual(main.turn_context(self.game["id"])["discoveries"], set())
        saved = main.read_game(self.game["id"])
        self.assertEqual(saved["revision"], 0)
        self.assertEqual(saved["messages"], self.game["messages"])
        self.assertEqual(saved["backlog"][-1]["status"], "internal_error")
        with self.db:
            self.db.execute("DROP TRIGGER reject_commit")
        self.assertEqual(self.play("I examine the lower hinge.", 0, "retry").json()["revision"], 1)

    def test_failed_replacement_preserves_confirmable_proposal(self):
        with patch.object(main, "WORLD", engine.INN):
            self.game = self.client.post("/api/games").json()
        proposed = self.play("I could do with a beer", 0, "preview").json()["pending_action"]
        with patch.object(main, "generate_turn", side_effect=ModelError("Throttled")):
            self.assertEqual(self.play("/buy meal", 0, "replacement").status_code, 502)
        self.assertEqual(main.read_game(self.game["id"])["pending_action"], proposed)
        path = self.base + "/pending/" + proposed["id"] + "?recent=true"
        result = self.client.post(path, json={"decision": "confirm"}).json()
        self.assertEqual(result["state"]["silver"], 22)
        self.assertTrue(self.client.post(path, json={"decision": "confirm"}).json()["request_replayed"])
        self.assertEqual(self.client.post(path, json={"decision": "cancel"}).status_code, 409)

    def test_projection_delta_matches_full_rebuild_including_shared_location_edges(self):
        state = self.game["state"]
        for owner, where in (("floor", "cell"), ("player", "cell"), ("player", "corridor"),
                             ("floor", "corridor"), ("broken", "corridor")):
            new = copy.deepcopy(state)
            new["location"] = where
            new["objects"]["mug"] = dict(location=where, material="glass", source="narration",
                                         name="mug", condition="broken" if owner == "broken" else "intact")
            new["inventory"] = ["mug"] if owner == "player" else []
            new["item_owners"]["mug"] = owner
            new["floor_locations"] = {"mug": where} if owner == "floor" else {}
            with self.db:
                self.registry.sync(new, state, changes=describe_changes(state, new))
                actual = self.registry.records({"player", "mug"})
                self.registry.rebuild(new)
                self.assertEqual(actual, self.registry.records({"player", "mug"}))
            state = new
        with patch.object(registry, "projection", side_effect=AssertionError("unneeded projection")):
            self.registry.sync(state, state, changes={})


class ContextTests(unittest.TestCase):
    def test_only_plain_conversation_with_one_identified_listener_can_swap_roles(self):
        def resolve(cast, **details):
            cmd = dict(type="social", actor="player", subject="visitor", response="speak")
            cmd.update(details)
            proposal = interpreter.Interpretation(actions=[dict(
                label="Ask", evidence="I ask the visitor", classification="explicit",
                explanation="A question", command=cmd)])
            messages = [{"role": "user", "content": "I ask the visitor"}]
            catalog = {"simple_requests": [], "social": [{"id": n} for n in cast]}
            return interpreter.translate(messages, catalog, lambda *args: proposal, {})

        cmd = resolve(["visitor"]).actions[0].command
        self.assertEqual((cmd.actor, cmd.subject), ("visitor", None))
        with self.assertRaises(InvalidModelOutput):
            resolve(["visitor", "witness"])
        for extra in (dict(subject="missing"), dict(subject=None), dict(disclosures=["name"]),
                      dict(response="strike", tool="baton"), dict(attitude="hostile"),
                      dict(response="permit"), dict(decision="accepted")):
            with self.subTest(extra=extra), self.assertRaises(InvalidModelOutput):
                resolve(["visitor"], **extra)

    def test_only_model_summary_metadata_is_discarded(self):
        raw = dict(narration="It nods.", summary="A nod.", timing="now", next_move="player",
                   active_agreements=[{"give": "key"}], appearance_changes=[], participants=["visitor"])
        with self.assertRaises(ValueError):
            engine.NarratedTurn.model_validate(raw)
        def parse(**changes):
            return parse_response("narrate", json.dumps({**raw, **changes}), engine.NarratedTurn)
        self.assertEqual(parse(), engine.NarratedTurn(narration="It nods.", summary="A nod."))
        for change in (dict(summary=""), dict(narration=""), dict(state={"health": 1}),
                       dict(inventory=["key"]), dict(health=1), dict(unexpected="other")):
            with self.subTest(change=change), self.assertRaises(InvalidModelOutput):
                parse(**change)

    def test_review_alias_preserves_strict_narrator_contract(self):
        def parse(**fields):
            data = {"narration": "A nod.", "summary": "They spoke.", **fields}
            return parse_response("narrate", json.dumps(data), engine.NarratedTurn)

        alias = {"1": {"respect": 1}}
        result = parse(review_actions=alias, reflections={"1": {"trust": 1}})
        self.assertEqual((result.reflections["1"].trust, result.reflections["1"].respect), (1, 0))
        self.assertEqual(parse(review_actions={"1": "person_4", "2": {"trust": 100}}).reflections, {})
        with self.assertRaises(InvalidModelOutput):
            parse(review_actions=alias, state={"health": 100})
        with self.assertRaises(InvalidModelOutput):
            parse(review_actions=alias, summary="")

    def test_private_fields_and_unrelated_distant_relationships_stay_out(self):
        state = dict(engine.WORLD["initial_state"], hidden_quest="secret",
                     relationships={"vesper": "devoted", "far_king": "friend"})
        view = local_state(state, engine.WORLD)
        self.assertNotIn("hidden_quest", view)
        self.assertEqual(view["relationships"], {"vesper": "devoted"})
        mentioned = local_state(state, engine.WORLD, "I pray to the far king.")
        self.assertEqual(mentioned["relationships"], state["relationships"])

    def test_old_rooms_and_rejected_attempts_cannot_establish_props(self):
        messages = [{"role": role, "content": s} for pair in (
            ("look", "A red mug."), ("travel", "You arrive."), ("buy", "No spare mug."),
            ("wait", "A wooden stool.")) for role, s in zip(("user", "assistant"), pair)]
        recent = [[{"status": "applied"}], [{"status": "blocked"}],
                  [{"command": {"type": "move"}}], [{"status": "applied"}]]
        self.assertEqual(local_history(messages, recent), messages[-2:])
        recent[2][0]["status"] = "blocked"
        self.assertEqual(local_history(messages, recent), messages[:2] + messages[-2:])

    def test_narration_projection_does_not_mutate_or_duplicate_the_receipt(self):
        outcome = dict(status="applied", message="A sharp crack.", consequences=[
            dict(kind="noise", status="applied", message="A sharp crack."),
            dict(kind="impact", status="excluded", message="Not applied.")],
            command=dict(type="apply_force", target="wall", surface_hint="unverified"))
        saved = copy.deepcopy(outcome)
        public = json.dumps(narration_context([outcome], {}, {}))
        self.assertEqual(outcome, saved)
        self.assertEqual(public.count("A sharp crack."), 1)
        self.assertNotIn("Not applied", public)
        self.assertNotIn("unverified", public)

    def test_malformed_envelope_or_daily_quota_never_reinterpreted(self):
        for body, status in (({"choices": [None]}, 200), ({"choices": []}, 200),
                             ({"error": "Requests per day exceeded"}, 429)):
            with self.subTest(body=body), patch.dict(os.environ, GROQ_API_KEY="fixture"):
                response = httpx.Response(status, json=body, headers={"retry-after": "1"},
                                          request=httpx.Request("POST", "https://example.invalid"))
                with patch.object(engine.httpx, "post", return_value=response) as post:
                    import interpreter
                    with self.assertRaises(ModelError) as error:
                        interpreter.translate([], {}, engine.call_model, {"playtest": True})
                    self.assertEqual(post.call_count, 1)
                    if status == 429:
                        self.assertIn("daily limit", str(error.exception))
