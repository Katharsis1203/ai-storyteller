"""Offline tests for the boundary between player wording, model proposals and requests."""
from copy import deepcopy
import json
import unittest

import engine
import interpreter
from interpreter_context import check_catalog
from model_input import InvalidModelOutput
from perception import visible_world


class InterpreterBoundaryTests(unittest.TestCase):
    def candidate(self, text, command=None, classification="explicit", **kwargs):
        return interpreter.Candidate(label="Attempt", evidence=text, explanation="Current action",
                                     classification=classification, command=command, **kwargs)

    def review(self, action, *candidates, world=None):
        return interpreter.decide(interpreter.Interpretation(actions=list(candidates)),
                                  action, world or engine.WORLD, {}, "ai")

    def probe(self, here):
        scene = engine.INN if here == "inn" else engine.WORLD
        state = dict(scene["initial_state"], location=here)
        features = {k: v for k, v in scene.get("features", {}).items()
                    if v.get("location", v.get("attachment", {}).get("location", "cell")) == here}
        npcs = [n for n in scene["npcs"] if n["location"] == here]
        scene = dict(scene, features=features, npcs=npcs)
        data = interpreter.catalog(visible_world(scene, set()), state)
        return interpreter.interpretation_messages("I look up", {}, data, state, [])

    def test_prompt_guide_and_allowed_commands_match_room_capabilities(self):
        for room in ("cell", "watchroom", "inn"):
            with self.subTest(room=room):
                messages = self.probe(room)
                instructions = messages[0]["content"]
                payload = json.loads(messages[1]["content"].split("\n", 1)[1])
                guide = payload["response_guide"]
                catalog = payload["catalog"]
                # Compare only top-level requests, never nested effects such as an NPC gift.
                commands = guide["Candidate"]["command?"].split("|")
                available = {t for name in commands if name != "null"
                             for t in guide[name]["type"].split("|")}
                self.assertEqual(available, set(catalog["simple_requests"]) | set(interpreter.command_types(catalog)))
                self.assertTrue({"pickup", "extract", "apply_force", "throw"} <= available)
                self.assertIn("null", commands)
                self.assertEqual(guide["Candidate"]["evidence"], "string 1-2000")
                self.assertEqual(instructions.count("Allowed command.type values:"), 1)
                listed = instructions.split("Allowed command.type values: ", 1)[1].rstrip(".").split(", ")
                self.assertCountEqual(listed, available)
                self.assertIn('"classification":"explicit"', instructions)
                self.assertIn("A command type is never a classification", instructions)
                if room == "cell":
                    self.assertNotIn("social", available)
                    self.assertNotIn("reflection", instructions)
                    self.assertNotIn("responding NPC", instructions)
                if room == "watchroom":
                    self.assertIn("give", available)  # A prior pickup can supply the item.
                    self.assertNotIn("injury", available)
                    self.assertNotIn("injury benchmarks", instructions)
                    self.assertEqual(guide["Reflection"]["significance?"], "integer 1-5")
                    self.assertIn("responding NPC's ID from catalog.social, never player", instructions)
                    self.assertIn("explicit social action", instructions)
                    self.assertIn("without requesting food or a transfer", instructions)
                    self.assertIn("Never infer an introduction", instructions)
                if room == "inn":
                    self.assertNotIn("interact", available)
                    self.assertNotIn("rituals", instructions)

    def test_projection_omits_only_repeated_facts_and_keeps_targets_and_history(self):
        state = dict(objects={
            "rag": dict(name="Dark rag", location="cell", source="narration", condition="intact",
                        material="linen", properties=dict(wear="worn", position="near the door")),
            "spool": dict(name="Spool", location="cell", material="wood", properties=dict(size="small")),
        }, item_owners={"rag": "floor"})
        catalog = dict(simple_requests=["observe"],
                       features={"bar": dict(integrity=30, discretionary=["Sheds flakes."], condition="Rusted.")},
                       apply_force={"bar": dict(material="iron", condition="corroded", methods=["pull"]),
                                    "rag": dict(material="linen")})
        facts = dict(rag=dict(condition="intact", material="linen", wear="worn"),
                     bar=dict(integrity=30, discretionary=["Sheds flakes."], material="iron", condition="attached"))
        history = [dict(role="user", content="I point at the rag."),
                   dict(role="assistant", content="It lies near the door.")]
        before = deepcopy((state, catalog, facts, history))
        messages = interpreter.interpretation_messages("I take it.", facts, catalog, state, history)
        payload = json.loads(messages[1]["content"].split("\n", 1)[1])
        self.assertEqual(payload["entity_facts"], facts)
        self.assertEqual(list(payload["entity_facts"]), sorted(facts))
        self.assertEqual(payload["state"]["objects"]["rag"],
                         dict(name="Dark rag", location="cell", source="narration",
                              properties=dict(position="near the door")))
        self.assertEqual(payload["state"]["objects"]["spool"], state["objects"]["spool"])
        self.assertEqual(payload["state"]["item_owners"], state["item_owners"])
        self.assertEqual(payload["catalog"]["features"]["bar"], dict(condition="Rusted."))
        self.assertEqual(payload["catalog"]["apply_force"],
                         {"bar": dict(condition="corroded", methods=["pull"]), "rag": {}})
        self.assertEqual(messages[2:-2], history)
        self.assertEqual((state, catalog, facts, history), before)

    def test_optional_target_documents_null_and_accepts_omission(self):
        guide = interpreter.field_guide(("observe",), ("throw",))
        self.assertEqual(guide["ThrowCommand"]["target?"], "string 1-100|null")
        attempt = dict(type="throw", item="rag")
        first = self.candidate("I toss the rag", attempt)
        second = self.candidate("I toss the rag", dict(attempt, target=None))
        self.assertEqual(first.command, second.command)

    def test_scene_request_enum_matches_catalog_validation(self):
        data = {"simple_requests": ["wait"], "interact": {"wheel": "Turn wheel"}}
        guide = interpreter.field_guide(("wait",), interpreter.command_types(data))
        self.assertEqual(guide["SceneCommand"]["type"], "interact")
        self.assertEqual(guide["SimpleCommand"]["type"], "wait")
        for kind, target in (("interact", "wheel"), ("interact", "door"), ("move", "wheel")):
            parsed = interpreter.Interpretation(actions=[
                self.candidate("I try", dict(type=kind, target=target))])
            if (kind, target) == ("interact", "wheel"):
                check_catalog(parsed, data)
            else:
                with self.assertRaises(InvalidModelOutput):
                    check_catalog(parsed, data)

    def test_preparation_uses_current_sentence_even_for_short_evidence(self):
        force = self.candidate("pull the bar", dict(type="apply_force", method="pull", target="rusted_bar"))
        throw = self.candidate("throw the brick", dict(type="throw", item="loose_brick"))
        for candidate in (force, throw):
            self.assertEqual(self.review("I prepare to " + candidate.evidence, candidate)["decision"], "confirm")
            self.assertEqual(self.review("I do not move. I " + candidate.evidence, candidate)["decision"], "execute")
            self.assertEqual(self.review("I didn’t " + candidate.evidence, candidate)["decision"], "confirm")

    def test_absence_depends_on_active_room_and_present_objects(self):
        text = "I sit on a chair"
        candidate = self.candidate(text, classification="unsupported")
        state = engine.WORLD["initial_state"]
        for where, held, missing in (("cell", [], True), ("watchroom", [], False), ("cell", ["oak_chair"], False)):
            world = interpreter.local_world(engine.WORLD, dict(state, location=where, inventory=held), text, set())
            result = self.review(text, candidate, world=world)
            self.assertEqual("obstacles" in result, missing)
            self.assertEqual("narrative_only" in result, not missing)

    def test_optional_proposals_remain_paired_after_deduplication(self):
        attack = self.candidate("hit the guard", dict(type="apply_force", target="renn", method="strike"),
                                reflection=dict(significance=2, fear=2))
        duplicate = self.candidate("hit the guard", dict(type="apply_force", target="renn", method="strike"),
                                   consequences=[dict(kind="noise", reason="Duplicate")])
        throw = self.candidate("throw the brick", dict(type="throw", item="loose_brick"),
                               consequences=[dict(kind="noise", reason="Projectile landing")])
        result = self.review("I hit the guard and throw the brick", attack, duplicate, throw)
        self.assertEqual([c["type"] for c in result["commands"]], ["apply_force", "throw"])
        for key in ("request_labels", "consequence_proposals", "modifier_proposals", "encounter_notes"):
            self.assertEqual(len(result[key]), 2)
        self.assertEqual(result["encounter_notes"][0]["reflection"]["fear"], 2)
        self.assertEqual(result["consequence_proposals"], [[], [dict(kind="noise", reason="Projectile landing")]])
