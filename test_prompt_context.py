import json
import unittest
from unittest.mock import patch
from pydantic import ValidationError

import engine
import interpreter
from rules import Resolution
from diagnostics import readable_attempt
from identity import IdentityView
from perception import visible_world


class PromptContextTests(unittest.TestCase):
    def test_paraphrased_intent_and_unearned_advantages(self):
        pickup = dict(label="Collect", evidence="I pick up the rusted bar from the floor",
                      classification="explicit", explanation="Acquire tool",
                      command=dict(type="pickup", target="rusted_bar"))
        force = dict(label="Push", evidence="force open the door", classification="explicit",
                     explanation="Open it", command=dict(type="apply_force", target="door",
                     method="push", tool="rusted_bar", discretionary=[
                         dict(kind="leverage", item="rusted_bar", evidence="using both arms")]))
        parsed = interpreter.Interpretation(actions=[pickup, force])
        action = "equip the rusted bar and then force open the door"
        result = interpreter.decide(parsed, action, engine.WORLD, {}, "ai")
        self.assertEqual(result["decision"], "execute")
        self.assertEqual([c["type"] for c in result["commands"]], ["pickup", "apply_force"])
        self.assertEqual(result["commands"][1]["discretionary"], [])
        self.assertEqual(result["interpretation"]["actions"][0]["evidence"], pickup["evidence"])
        self.assertTrue(parsed.actions[1].command.discretionary)
        for prefix in ("I remember", "I might", "I do not"):
            result = interpreter.decide(interpreter.Interpretation(actions=[pickup]),
                                        prefix + " equip the rusted bar", engine.WORLD, {}, "ai")
            self.assertEqual(result["decision"], "confirm")
        for action in ("I equip the sword", "I inspect the rusted bar. I avoid the rusted bar."):
            result = interpreter.decide(interpreter.Interpretation(actions=[pickup]),
                                        action, engine.WORLD, {}, "ai")
            self.assertEqual(result["decision"], "clarify")
            self.assertEqual(result["commands"], [])

    def test_model_optional_entries(self):
        command = dict(type="apply_force", target="rusted_bar", method="pull", discretionary=None)
        action = dict(label="Pull", evidence="I pull", classification="explicit",
                      explanation="Direct attempt", command=command, consequences=None, modifiers=None)
        payload = dict(actions=[action])
        trace = {}
        with patch.dict("os.environ", GROQ_API_KEY="test"), patch("engine.httpx.post") as post:
            post.return_value.is_error = False
            post.return_value.json.return_value = {"choices": [
                {"finish_reason":"stop", "message":{"content":json.dumps(payload)}}]}
            parsed = engine.call_model("interpret", [], interpreter.Interpretation, trace)
        candidate = parsed.actions[0]
        self.assertEqual((candidate.command.discretionary, candidate.modifiers, candidate.consequences),
                         ([], [], []))
        self.assertEqual(json.loads(trace["calls"][0]["response"]["choices"][0]["content"]), payload)
        with self.assertRaises(ValidationError):
            interpreter.Interpretation.model_validate(payload)
        for invalid in [dict(actions=None), dict(actions=[dict(action, modifiers={})]),
                        dict(actions=[dict(action, consequences=[None])]),
                        dict(actions=[dict(action, command=dict(command, method=None))])]:
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                interpreter.Interpretation.model_validate_json(
                    json.dumps(invalid), strict=True, context={"model_response": True})

    def payload(self, scene, known=()):
        state = scene["initial_state"]
        catalog = interpreter.catalog(visible_world(scene, known), state)
        messages = interpreter.interpretation_messages("I look up", {}, catalog, state, [])
        return json.loads(messages[1]["content"].split("\n", 1)[1])

    def test_cell_compact_guide_retains_compound_commands(self):
        cell = self.payload(engine.WORLD)
        guide = cell["response_guide"]
        for name in ("ForceCommand", "ThrowCommand", "PickupCommand", "InjuryCommand",
                     "Modifier", "Circumstance", "ConsequenceProposal", "FactReference"):
            self.assertIn(name, guide)
        for word in ("GiveCommand", "BuyCommand", "take_letter", "use_leaf", "loose_brick"):
            self.assertNotIn(word, json.dumps(cell))
        full = interpreter.Interpretation.model_json_schema()
        self.assertIn("BuyCommand", full["$defs"])
        self.assertLess(len(json.dumps(guide)), len(json.dumps(full)) // 2)

    def test_inn_keeps_trade_without_cell_only_injury(self):
        guide = self.payload(engine.INN)["response_guide"]
        self.assertIn("GiveCommand", guide)
        self.assertIn("BuyCommand", guide)
        self.assertIn("accept_challenge", guide["SimpleCommand"]["type"])
        self.assertNotIn("InjuryCommand", guide)

    def test_attachment_only_described_once(self):
        data = self.payload(engine.WORLD, {"rusted_bar"})["catalog"]
        self.assertNotIn("attachment", data["features"]["rusted_bar"])
        self.assertNotIn("brace", data["apply_force"]["rusted_bar"])
        self.assertNotIn("resists", data["apply_force"]["rusted_bar"])

    def test_missing_usage_does_not_imply_zero_cost(self):
        calls = [{"stage":"interpret","response":{"usage":{"prompt_tokens":2500,"completion_tokens":100}}},
                 {"stage":"narrate","http_status":429}]
        result = readable_attempt({"id":"a","request":{"action":"test"},"trace":{"calls":calls}})
        summary = next(s["summary"] for s in result["stages"] if s["title"]=="Model token usage")
        self.assertIn("2,600", summary)
        self.assertIn("partial", summary)


class NarrationPromptTests(unittest.TestCase):
    def plan(self, *commands, current=(), actor=False):
        state = engine.WORLD["initial_state"]
        cast = [dict(id="local", name="Ada", location="cell", unknown_name="the visitor")] if actor else []
        scene = dict(engine.WORLD, npcs=cast, _situation_entities=["cell", "player"],
                     _situation=current, _scene_history=["The visitor makes a promise."])
        outcomes = [dict(status="applied", command=cmd, message="Resolved.") for cmd in commands]
        return engine.build_plan(
            before=state, resolution=Resolution(state, outcomes, []), origin=scene, scene=scene,
            summary="It is your turn.", action="I remember a throw and a strike.", known=set(),
            discovered=set(), history=[], view=IdentityView(scene, state), interpretation={},
            instructions=engine.PROMPT + "\n" + engine.NARRATOR_PROMPT, directed=False, rejected=False)

    def test_narration_uses_resolved_outcomes_not_action_keywords(self):
        idle = self.plan(dict(type="observe")).messages[0]["content"]
        self.assertNotIn("releases the item", idle)
        self.assertNotIn("retains its tool", idle)
        combined = self.plan(dict(type="apply_force", method="strike"), dict(type="throw"))
        guide = combined.messages[0]["content"]
        self.assertIn("releases the item", guide)
        self.assertIn("retains its tool", guide)
        self.assertIn("target_changed", guide)

    def test_dialogue_requires_summary_and_explicit_disclosure_for_names(self):
        exchange = dict(type="social", response="speak", actor="local")
        guide = self.plan(exchange, actor=True).messages[0]["content"]
        self.assertIn("narration and summary must be nonempty strings", guide)
        self.assertIn("single plain summary string", guide)
        self.assertIn("Never make those details separate JSON fields", guide)
        self.assertIn("No extra keys", guide)
        self.assertIn("unknown_name", guide)
        self.assertNotIn("say their exact stored name", guide)
        intro = self.plan(dict(exchange, disclosures=["name"]), actor=True)
        self.assertIn("say their exact stored name", intro.messages[0]["content"])

    def test_scene_memory_add_always_available_and_edits_require_visible_entries(self):
        empty = self.plan(dict(type="observe"))
        guide = empty.messages[0]["content"]
        for term in ("operation=add", "prop=", "new_items", "placement=floor"):
            self.assertIn(term, guide)
        self.assertNotIn("operation=update", guide)
        self.assertNotIn("placement=player", guide)
        self.assertFalse(empty.shown_ids)
        detail = "A small mug rests beside the door."
        active = self.plan(dict(type="wait"), actor=True, current=[dict(id=4, detail=detail, entities=["cell"])])
        guide = active.messages[0]["content"]
        for term in ("operation=update", "remove", "placement=player", "unknown_name"):
            self.assertIn(term, guide)
        self.assertEqual(active.shown_ids, {4})
        self.assertIn(detail, active.messages[3]["content"])
        self.assertIn("It is your turn.", active.messages[2]["content"])
        self.assertIn("The visitor makes a promise.", active.messages[2]["content"])
