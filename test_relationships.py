import copy
import unittest
from unittest.mock import patch

import engine
import perception
import rules
from memory import Memory
from relationships import migrate_attachments, placement


class PlacementTests(unittest.TestCase):
    def setUp(self):
        self.world = engine.WORLD
        self.state = copy.deepcopy(self.world["initial_state"])
        self.pull = dict(type="apply_force", target="rusted_bar", method="pull")

    def test_migration_is_repeatable_and_preserves_owned_items(self):
        state = dict(self.state, location="corridor", flags=dict(
            rusted_bar_detached=True, loose_brick_detached=True, door_pried=True),
            inventory=["loose_brick"], item_owners={"loose_brick":"player"})
        for _ in range(2):
            migrate_attachments(state, self.world)
            self.assertEqual(state["flags"], {"door_pried":True})
            self.assertEqual(state["floor_locations"], {"rusted_bar":"cell"})
            self.assertEqual(placement(state, self.world, "loose_brick"), {"held_by":"player"})
            self.assertEqual(placement(state, self.world, "rusted_bar"), {"located_in":"cell"})
            rules.GameState.model_validate(state)

    def test_prepared_pull_and_collection(self):
        action = "approach the bar at a more prepared stance, bracing myself to pull with more strength and pull"
        technique = dict(affected_outcome="force", basis="technique", direction="increase",
                         magnitude="moderate", evidence="braced stance for stronger pull",
                         justification="A stable stance improves leverage.")
        result = rules.resolve_commands(self.state, [self.pull], self.world, modifiers=[[technique]], action=action)
        self.assertTrue(result.outcomes[0]["success"])
        self.assertEqual(result.outcomes[0]["relationships"], [
            {"object":"rusted_bar", "from":{"attached_to":"door"}, "to":{"located_in":"cell"}}])
        self.assertNotIn("rusted_bar_detached", result.state["flags"])
        held = rules.resolve_commands(result.state, [dict(type="pickup",target="rusted_bar")], self.world)
        self.assertEqual(held.outcomes[0]["relationships"][0]["to"], {"held_by":"player"})
        self.assertNotIn("floor_locations", held.state)
        view = Memory(self.world, held.state, {"rusted_bar"}, [])
        self.assertEqual(view.facts["rusted_bar"]["relationships"], {"held_by":"player"})
        self.assertTrue(view.facts["rusted_bar"]["discretionary"])

    def test_failed_pull_rejects_false_breakage_in_either_channel(self):
        result = rules.resolve_commands(self.state, [self.pull], self.world)
        self.assertFalse(result.outcomes[0]["success"])
        self.assertEqual(result.outcomes[0]["changes"], {})
        for bad in ("summary", "narration"):
            data = dict(narration="The iron holds.", summary="The bar held.")
            data[bad] = "A fragment snaps off, rattling onto the stone."
            trace = {}
            with patch.object(engine, "mode", return_value="groq"), patch.object(
                    engine, "call_model", return_value=engine.NarratedTurn(**data)):
                answer = engine.generate_turn(self.state, "The cell is dark.", "Pull the bar",
                                              trace, result, {"rusted_bar"})
            self.assertIn("holds", answer.narration)
            self.assertNotIn("fragment", answer.summary)
            self.assertIn("continuity_fallback", trace)

    def test_inspection_scope(self):
        for action in ["i examine the cell door containing me",
                       "look at the rods on the barred wall, look for any weak or odd bars"]:
            self.assertIn("rusted_bar", perception.explored(self.world, action))
        self.assertNotIn("loose_brick", perception.explored(self.world, "I examine each brick in the southern wall"))
        self.assertIn("loose_brick", perception.explored(self.world, "I examine each brick in the western wall"))
        self.assertEqual(perception.explored(self.world, "I listen", ["loose_brick"]), set())
        self.assertEqual(perception.explored(self.world, "I remember examining the door", ["rusted_bar"]), set())
        self.assertEqual(perception.explored(self.world, "I study the door", ["rusted_bar", "loose_brick"]), {"rusted_bar"})

    def test_new_fixture_without_special_flags_or_floor_text(self):
        world = dict(self.world, items={"hook":"Iron hook"}, features={"hook":dict(
            attached_to="wall", discretionary=["The tip is dull."],
            attachment=dict(location="cell",material="iron",condition="partly_withdrawn",
                            methods=["pull"],resists="The hook holds."))})
        result = rules.resolve_commands(self.state, [dict(self.pull,target="hook"),
                                        dict(type="pickup",target="hook")], world)
        self.assertEqual(result.state["inventory"], ["hook"])
        self.assertEqual(result.outcomes[0]["relationships"][0]["from"], {"attached_to":"wall"})
        self.assertEqual(result.outcomes[1]["relationships"][0]["to"], {"held_by":"player"})
        self.assertEqual(result.state["flags"], self.state["flags"])
