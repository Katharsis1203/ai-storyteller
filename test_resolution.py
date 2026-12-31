"""Offline regression cases for the batch boundary and shared physical placement."""
import copy
import unittest
from unittest.mock import patch

import rules
from objects import Prop


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        self.npc = dict(id="guide", name="Ari", location="hall", agency=dict(
            hostility="angry", capability="navigate", agreement="agreed", destination="dock"))
        self.world = dict(
            locations={"hall": {"exits": ["dock"], "hard_surfaces": {"wall": "stone"}},
                       "dock": {"exits": ["hall"]}},
            npcs=[self.npc], features={}, items={}, _zone={"rooms": {}},
        )
        self.state = rules.GameState(
            location="hall", health=10, max_health=10, flags={}, inventory=[], item_owners={}, silver=0,
        ).model_dump()

    def resolve(self, *commands, **kwargs):
        return rules.resolve_commands(self.state, list(commands), self.world, **kwargs)

    def mug(self, owner="floor", material="porcelain"):
        self.state["objects"]["mug"] = dict(name="mug", condition="intact", location="hall",
                                              material=material, source="narration")
        self.state["item_owners"]["mug"] = owner
        if owner == "floor":
            self.state["floor_locations"] = {"mug": "hall"}
            self.state["objects"]["mug"]["properties"] = {"position": "beside the wall"}
        elif owner == "player":
            self.state["inventory"].append("mug")

    def test_contact_uses_material_family_for_soft_and_saved_objects(self):
        for material in ("glass", "ceramic", "porcelain"):
            with self.subTest(material=material):
                self.world["_props"] = {"mug": Prop(name="mug", material=material).model_dump()}
                hit = dict(type="apply_force", target="mug", method="strike")
                soft = self.resolve(hit)
                self.mug(material=material)
                saved = self.resolve(hit)
                for result in (soft, saved):
                    self.assertEqual(result.state["item_owners"], {"mug": "broken"})
                    self.assertNotIn("floor_locations", result.state)
                    self.assertEqual(result.state["health"], 9)
                    self.assertIn("noise", [c["kind"] for c in result.outcomes[0]["consequences"]])
                self.assertEqual(saved.outcomes[0]["assessment"]["resistance"],
                                 soft.outcomes[0]["assessment"]["resistance"])
                self.state = rules.GameState(location="hall", health=10, max_health=10, flags={},
                                             inventory=[], item_owners={}, silver=0).model_dump()

    def test_tool_or_projectile_can_break_without_leaving_a_phantom_item(self):
        self.mug("player")
        for cmd in (dict(type="throw", item="mug", target="wall"),
                    dict(type="apply_force", method="strike", tool="mug", target="wall")):
            with self.subTest(cmd=cmd):
                result = self.resolve(cmd)
                self.assertEqual(result.state["item_owners"], {"mug": "broken"})
                self.assertEqual(result.state["health"], 10)
                self.assertFalse(result.state["inventory"])
                self.assertNotIn("floor_locations", result.state)

    def test_pickup_inside_accepted_handover_clears_the_last_floor_link(self):
        self.mug()
        request = dict(type="social", actor="guide", decision="accepted",
                       request=dict(type="give", item="mug"))
        result = self.resolve(request)
        self.assertEqual(result.outcomes[0]["fulfillment"], "completed", result.outcomes)
        self.assertEqual(result.state["inventory"], ["mug"])
        self.assertNotIn("floor_locations", result.state)
        self.assertNotIn("properties", result.state["objects"]["mug"])
        self.assertEqual(result.state, result.events[-1]["after"])

    def test_floor_handover_and_owner_move_preserve_placement(self):
        self.mug()
        take = dict(type="give", source="floor", target="guide", item="mug")
        depart = dict(type="social", actor="guide", response="assist", subject="navigate")
        result = self.resolve(take, depart)
        self.assertEqual(result.state["item_owners"], {"mug": "guide"})
        self.assertEqual(result.state["objects"]["mug"]["location"], "dock")
        self.assertNotIn("floor_locations", result.state)
        self.assertEqual(result.events[0]["after"]["objects"]["mug"]["location"], "hall")
        self.assertEqual(result.events[0]["after"], result.events[1]["before"])
        self.assertEqual(result.events[-1]["after"], result.state)
        # Mutating a final result or the original input cannot rewrite the ledger.
        result.state["objects"]["mug"]["location"] = "other"
        self.state["item_owners"].clear()
        self.assertEqual(result.events[-1]["after"]["objects"]["mug"]["location"], "dock")
        self.assertEqual(result.events[0]["before"]["item_owners"], {"mug": "floor"})

    def test_inaccessible_receiver_cannot_get_the_item_by_direct_transfer(self):
        self.mug()
        self.npc["agency"]["within_reach"] = False
        before = copy.deepcopy(self.state)
        result = self.resolve(dict(type="pickup", target="mug"), dict(type="give", item="mug", target="guide"))
        self.assertEqual(result.state, before)
        self.assertFalse(result.events)
        self.assertEqual(result.chains[1]["status"], "blocked")

    def test_bad_proposal_alignment_blocks_before_dispatch(self):
        commands = [dict(type="wait"), dict(type="observe")]
        for field in ("modifiers", "proposals"):
            result = self.resolve(*commands, **{field: [[]]})
            self.assertEqual(result.outcomes[0]["status"], "blocked")
            self.assertFalse(result.chains)

    def test_one_full_diff_per_root(self):
        with patch.object(rules, "describe_changes", wraps=rules.describe_changes) as diff:
            result = self.resolve(dict(type="observe"), dict(type="wait"))
        self.assertEqual(diff.call_count, 2)
        self.assertEqual(len(result.events), 2)
