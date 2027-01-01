"""Player-composed turns exercise the real HTTP and save paths with no network."""
import json
import os
import unittest
from unittest.mock import patch

import engine
import test_registry
from benchmark import provider_reply


def step(kind, **fields):
    return dict(type=kind, fields=fields)


class QueueTests(unittest.TestCase):
    setUp = test_registry.RegistryTests.setUp

    @property
    def entities(self):
        return self.game["action_book"]["entities"]

    @property
    def base(self):
        return "/api/games/" + self.game["id"]

    def devoted(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        return next(k for k, v in self.entities.items() if v["name"] == "rat")

    def post(self, *steps, **kwargs):
        payload = dict(revision=self.game["revision"], queue=list(steps))
        return self.client.post(self.base + "/turn?recent=true", json={**payload, **kwargs})

    def act(self, *steps, **kwargs):
        response = self.post(*steps, **kwargs)
        self.assertEqual(response.status_code, 200, response.text[:200])
        self.game = response.json()
        return self.game["last_changes"]["outcomes"]

    def live(self, *steps, replies, **kwargs):
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx, "post", side_effect=[provider_reply(r) for r in replies]) as post:
            result = self.act(*steps, **kwargs)
        self.assertEqual(post.call_count, len(replies))
        return result

    def test_no_hidden_targets_or_player_selected_results(self):
        for term in ("loose_brick", "rusted_bar", "brass_key", "vesper", "pipkin", "pry", "hinge"):
            self.assertNotIn(term, json.dumps(self.game["action_book"]).lower())
        rat = self.devoted()
        self.assertNotIn("pipkin", json.dumps(self.game).lower())
        with patch.object(engine.httpx, "post", side_effect=AssertionError):
            for choice in (step("damage"), step("injury"), step("social"), step("give", source=rat),
                           step("pickup", target="loose_brick"), step("observe", target="rusted_bar"),
                           step("talk", target="pipkin"), step("talk", target=rat, decision="accepted"),
                           step("pickup", target="text:iron crown"), step("apply_force", target=rat,
                                method="strike", effort="maximum", damage="50"),
                           step("apply_force", target="wall", method="break", effort="normal"),
                           step("throw", item="brass_key", effort="normal"), step("move", target="exit:quay")):
                with self.subTest(choice=choice):
                    self.assertEqual(self.post(choice).status_code, 422)
        self.assertEqual(self.post(*[step("wait")]*7).status_code, 422)
        self.assertEqual(self.post(step("wait"), intent="inspect").status_code, 422)
        self.assertEqual(self.client.get(self.base).json()["revision"], 0)

    def test_player_text_is_not_interpreted_or_used_as_a_side_request(self):
        rat = self.devoted()
        self.live(step("talk", target=rat, speech="Hungry?"), action="I inspect the door and take a plum.",
                  replies=[dict(narration='The rat squeaks, “Always.”', summary="The rat is hungry.",
                                new_items=[dict(name="plum", placement="player", material="fruit")])])
        self.assertEqual(self.game["revision"], 1)
        self.assertIn("Hungry?", self.game["messages"][-2]["content"])
        self.assertIn("take a plum", self.game["messages"][-2]["content"])
        self.assertEqual(self.game["state"]["inventory"], [])
        self.assertNotIn("rusted_bar", self.entities)
        self.assertNotIn("pipkin", json.dumps(self.game).lower())
        trace = self.client.get(self.base + "/debug-report").json()["attempts"][-1]["trace"]
        self.assertEqual([c["stage"] for c in trace["calls"]], ["narrate"])
        self.assertEqual(trace["interpretation"]["source"], "player queue")
        self.assertIsNone(self.game["pending_action"])

    def test_multiple_inspections_chain_and_transfer(self):
        self.act(step("observe", target="door"), step("observe", target="wall", focus="base of the west wall"))
        self.assertIn("loose_brick", self.entities)
        self.assertIn("rusted_bar", self.entities)
        steps = [step("apply_force", target="loose_brick", method="pull", effort="normal"),
                 step("pickup", target="loose_brick"), step("throw", item="loose_brick", target="door", effort="normal")]
        result = self.act(*steps, request_id="ordered")
        self.assertEqual([o["command"]["type"] for o in result], ["apply_force", "pickup", "throw"])
        self.assertEqual(self.game["state"]["floor_locations"], {"loose_brick": "cell"})
        self.assertEqual(self.game["state"]["inventory"], [])
        self.assertTrue(self.post(*steps, revision=1, request_id="ordered").json()["request_replayed"])
        self.assertEqual(self.post(*steps[:-1], revision=1, request_id="ordered").status_code, 409)
        self.assertEqual(self.post(*steps, revision=1).status_code, 409)
        self.act(step("pickup", target="loose_brick"))
        self.assertIn("held", self.entities["loose_brick"]["roles"])
        self.act(step("drop", item="loose_brick"))
        self.assertIn("pickup", self.entities["loose_brick"]["roles"])

    def test_assess_only_supplied_approach_and_check_grounding(self):
        self.act(step("observe", target="door"))
        prep = "I brace my feet against the door"
        adjustment = dict(number=1, outcome="force", direction="increase", basis="technique",
                          evidence=prep, justification="Better support.")
        result = self.live(step("apply_force", target="rusted_bar", effort="normal", method="pull", approach=prep),
                           step("apply_force", target="wall", method="push", effort="normal"),
                           replies=[dict(adjustments=[adjustment, dict(adjustment, number=2),
                                                      dict(adjustment, evidence="Invented motion")]),
                                    dict(narration="The bar falls. The wall holds.", summary="The bar fell.")])
        self.assertEqual(result[0]["force_review"]["adjustment"], 1)
        self.assertEqual(len(result[0]["force_review"]["checks"]), 1)
        self.assertNotIn("force_review", result[1])
        self.assertEqual(self.game["state"]["floor_locations"], {"rusted_bar": "cell"})
        trace = self.client.get(self.base + "/debug-report").json()["attempts"][-1]["trace"]
        self.assertEqual([c["stage"] for c in trace["calls"]], ["assess", "narrate"])

    def test_ordinary_prop_appears_in_menu_and_promotes_only_on_use(self):
        detail = "A wooden cup rests on the floor."
        update = dict(operation="add", entities=["cell"], detail=detail, prop=dict(name="cup", material="wood"))
        self.live(step("wait"), replies=[dict(narration=detail, summary=detail, situation_updates=[update])])
        self.assertIn("cup", self.entities)
        self.assertNotIn("cup", self.game["state"]["objects"])
        self.act(step("observe", target="cup"))
        self.assertNotIn("cup", self.game["state"]["objects"])
        self.act(step("pickup", target="cup"))
        self.assertEqual(self.game["state"]["inventory"], ["cup"])
        self.assertEqual(self.game["state"]["objects"]["cup"]["material"], "wood")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM situation_props").fetchone()[0], 0)

    def test_collect_place_and_give_are_real_transfers(self):
        rat = self.devoted()
        self.act(step("extract", source="player", material="hair"))
        key, = self.game["state"]["inventory"]
        self.assertEqual(self.game["state"]["objects"][key]["material"], "hair")
        self.act(step("reposition", target=key, relation="beside", destination="wall"))
        self.assertEqual(self.game["state"]["objects"][key]["properties"]["position"], "beside the wall")
        self.act(step("pickup", target=key), step("give", item=key, target=rat))
        self.assertEqual(self.game["state"]["inventory"], [])
        self.assertEqual(self.game["state"]["item_owners"][key], rat)
        self.assertNotIn(key, self.entities)

    def test_selected_quote_must_be_grounded_in_local_history(self):
        detail = "A wooden cup lies on the floor."
        self.live(step("wait"), replies=[dict(narration=detail, summary=detail)])
        self.assertIn("cup", self.entities)
        self.assertNotIn("cup", self.game["state"]["objects"])
        self.assertEqual(self.post(step("pickup", target="text:wooden crown")).status_code, 422)
        self.act(step("pickup", target="text:wooden cup"))
        self.assertEqual(self.game["state"]["inventory"], ["cup"])
        self.assertEqual(self.game["state"]["objects"]["cup"]["material"], "wood")

    def test_travel_last_and_no_remote_objects(self):
        rat = self.devoted()
        prayer = next(k for k, e in self.entities.items() if "Vesper" in e["terms"])
        move = step("move", target="exit:corridor")
        self.assertEqual(self.post(move, step("wait")).status_code, 422)
        self.act(move)
        self.assertEqual(self.game["state"]["location"], "cell")
        self.act(step("interact", target=prayer), move)
        self.assertEqual(self.game["state"]["location"], "corridor")
        self.assertNotIn(rat, self.entities)
        self.assertEqual(self.post(step("talk", target=rat)).status_code, 422)
        self.assertEqual(self.post(step("observe", target="text:whiskers")).status_code, 422)
        self.act(step("observe", target="text:lamp"))

    def test_late_block_rolls_back_and_narrator_error_does_not_commit(self):
        self.act(step("observe", target="wall", focus="base of the west wall"))
        original = self.game["state"]
        result = self.act(step("apply_force", target="loose_brick", method="pull", effort="normal"),
                          step("move", target="exit:corridor"))
        self.assertEqual(result[0]["status"], "blocked")
        self.assertEqual(original, self.game["state"])
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx, "post", return_value=provider_reply({})):
            failed = self.post(step("apply_force", target="loose_brick", method="pull", effort="normal"))
        self.assertEqual(failed.status_code, 502)
        current = self.client.get(self.base).json()
        self.assertEqual(current["revision"], 2)
        self.assertEqual(current["state"], original)

    def test_turn_without_a_queue_still_accepts_freeform_input(self):
        self.act(step("wait"))
        action = "I look carefully around me."
        self.live(action=action, replies=[dict(actions=[dict(label="Observe", evidence=action,
                  classification="explicit", explanation="Examine the room", command=dict(type="observe"))]),
                  dict(narration="The floor is cold.", summary="The player examined the room.")])
        self.assertEqual(self.game["revision"], 2)
        self.assertEqual(self.game["messages"][-2]["content"], action)
