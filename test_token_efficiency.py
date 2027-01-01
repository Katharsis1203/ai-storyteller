"""Offline retries use real transactions and mock only the provider transport."""
import json
import os
import unittest
from unittest.mock import patch

import httpx

import diagnostics
import engine
import interpreter_context
import main
import benchmark
import test_pipeline
import test_registry


def reply(body, usage=None, status=200):
    return httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"),
                          json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(body)}}],
                                "usage": usage})


class RetryTests(unittest.TestCase):
    setUp = test_registry.RegistryTests.setUp
    base = test_pipeline.PipelineTests.base
    play = test_pipeline.PipelineTests.play

    action = "I scrape a little rust from the rusted bar and keep it."

    def interpretation(self, action=None):
        return reply(dict(actions=[dict(label="Collect rust", classification="explicit",
                         evidence=action or self.action, explanation="A small sample",
                         command=dict(type="extract", source="rusted_bar", material="rust", name="rust flakes"))]),
                     dict(prompt_tokens=1800, completion_tokens=100))

    def retry_row(self):
        return self.db.execute("SELECT * FROM narration_retries WHERE game_id=?", (self.game["id"],)).fetchone()

    @patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture")
    def test_failed_narrations_retry_only_narration_and_charge_once_per_call(self):
        responses = [
            self.interpretation(),
            reply(dict(narration="You try.", summary=""), dict(total_tokens=1120)),
            reply({}, status=429),
            reply(dict(narration="You collect the rust flakes.", summary="Collected rust."),
                  dict(prompt_tokens=1180, completion_tokens=45)),
        ]
        with patch.object(engine.httpx, "post", side_effect=responses) as post:
            self.assertEqual(self.play(self.action, 0, "first").status_code, 502)
            self.assertIsNotNone(self.retry_row())
            main.initialize()  # The pending retry also survives reopening the database.
            self.assertEqual(self.play(self.action, 0, "first").status_code, 502)
            self.assertEqual(main.read_game(self.game["id"])["state"], self.game["state"])
            result = self.play(self.action, 0, "refreshed").json()
            self.assertEqual(result["revision"], 1)
            self.assertEqual(result["state"]["inventory"], ["rust_flakes"])
            self.assertIsNone(self.retry_row())
            self.assertTrue(self.play(self.action, 0, "refreshed").json()["request_replayed"])
        self.assertEqual(post.call_count, 4)
        report = self.client.get(self.base + "/debug-report").json()
        self.assertEqual(len(report["state_events"]), 1)
        first, *retries = report["attempts"]
        for retry in retries:
            self.assertEqual(retry["trace"]["reused_interpretation"], first["id"])
            self.assertEqual([c["stage"] for c in retry["trace"]["calls"]], ["narrate"])
            self.assertEqual(retry["trace"]["resolved_changes"], first["trace"]["resolved_changes"])
        usage = report["token_usage"]
        self.assertEqual(usage["reported_tokens"], 4245)
        self.assertEqual(usage["by_stage"]["interpret"]["input_tokens"], 1800)
        self.assertEqual(usage["by_stage"]["narrate"]["total_only"], 1)
        self.assertEqual(usage["reused_interpretations"], 2)
        self.assertEqual(usage["calls_missing_usage"], 1)
        self.assertEqual(usage["reported_tokens_per_saved_live_turn"], 4245)
        self.assertIn("Reuse interpretation", self.client.get(self.base + "/backlog.txt").text)

    @patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture")
    def test_input_version_model_and_save_boundaries(self):
        # Fail during interpretation on each miss so the original proposal stays available.
        with patch.object(engine.httpx, "post", side_effect=[self.interpretation(), reply({}, status=503)]):
            self.assertEqual(self.play(self.action, 0).status_code, 502)

        def miss(action):
            with patch.object(engine.httpx, "post", return_value=reply({}, status=429)) as post:
                self.assertEqual(self.play(action, 0).status_code, 502)
                messages = post.call_args.kwargs["json"]["messages"]
                self.assertIn("response_guide", messages[1]["content"])

        miss(self.action + " Then I wait.")
        with patch.dict(os.environ, GROQ_MODEL="other-model"):
            miss(self.action)
        with patch("interpreter.RULES_VERSION", "other-rules"):
            miss(self.action)
        with patch.object(interpreter_context, "INTERPRETER_PROMPT", "Updated instructions"):
            miss(self.action)
        original = self.game
        self.game = self.client.post("/api/games").json()
        miss(self.action)
        self.game = original
        with self.db:
            self.db.execute("UPDATE games SET revision=1 WHERE id=?", (self.game["id"],))
        with patch.object(engine.httpx, "post", return_value=reply({}, status=429)) as post:
            self.assertEqual(self.play(self.action, 1).status_code, 502)
            self.assertIn("response_guide", post.call_args.kwargs["json"]["messages"][1]["content"])

    @patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture")
    def test_bad_proposal_does_not_bypass_validation(self):
        with patch.object(engine.httpx, "post", side_effect=[self.interpretation(), reply({}, status=503)]):
            self.assertEqual(self.play(self.action, 0).status_code, 502)
        for payload in ("bad JSON", json.dumps(dict(actions=[dict(label="Buy", classification="explicit",
                        evidence=self.action, explanation="Not in this room",
                        command=dict(type="buy", quantity=1, product="beer"))]))):
            with self.db:
                self.db.execute("UPDATE narration_retries SET proposal=?", (payload,))
            with patch.object(engine.httpx, "post", return_value=reply({}, status=429)) as post:
                self.assertEqual(self.play(self.action, 0).status_code, 502)
                self.assertIn("response_guide", post.call_args.kwargs["json"]["messages"][1]["content"])
        self.assertEqual(main.read_game(self.game["id"])["state"], self.game["state"])

    @patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture")
    def test_no_proposal_for_failed_interpretation_or_redacted_evidence(self):
        with patch.object(engine.httpx, "post", return_value=reply({}, status=429)):
            self.assertEqual(self.play(self.action, 0).status_code, 502)
        self.assertIsNone(self.retry_row())
        with patch.dict(os.environ, GROQ_API_KEY="rusted bar"), patch.object(
                engine.httpx, "post", side_effect=[self.interpretation(), reply({}, status=503)]):
            self.assertEqual(self.play(self.action, 0).status_code, 502)
        self.assertIsNone(self.retry_row())

    def test_missing_usage_and_demo_turns_are_not_paid_samples(self):
        result = diagnostics.token_summary([
            dict(mode="demo", status="committed"),
            dict(mode="groq", status="model_error", trace={"calls": [dict(stage="interpret")]})])
        self.assertIsNone(result["reported_tokens_per_saved_live_turn"])
        self.assertEqual(result["calls_missing_usage"], 1)
        self.assertEqual(result["saved_live_turns"], 0)
        self.assertIsNone(result["reported_tokens"])
        self.assertIsNone(result["by_stage"]["interpret"]["input_tokens"])

    def test_complete_prompt_benchmark_measures_each_stage_without_repeating_input(self):
        for start in ("normal", "devoted"):
            with self.subTest(start=start), patch.dict(os.environ, STORYTELLER_MODE="demo"):
                messages = []

                def measure(text):
                    messages.append(text)
                    return len(text)

                sizes = benchmark.prompt_sizes(self.client, start, measure)
                action = "I survey my surroundings very carefully."
                split = messages.index(action) + 1
                for batch, count in zip((messages[:split], messages[split:]), sizes, strict=True):
                    self.assertEqual(count, sum(map(len, batch)))
                    self.assertEqual("".join(batch).count(action), 1)
                self.assertIn("response_guide", messages[1])
                self.assertIn("action_outcomes", "".join(messages[split:]))
