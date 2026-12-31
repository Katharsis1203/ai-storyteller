import unittest

from memory import Memory, WINDOW, local_history, scene_history


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.world = {
            "locations": {"room": {"hard_surfaces": {"wall": "stone"}}},
            "items": {"sword": "Sword", "cache": "Cache"},
            "features": {"cache": {"discovery": {"reference": "cache"}}},
            "entity_facts": {"sword": {"material": "steel", "enchanted": False},
                             "cache": {"colour": "blue"}, "guard": {"mood": "tired"}},
            "npcs": [{"id": "guard", "location": "elsewhere"}],
        }
        self.state = {"location": "room", "inventory": ["sword"]}

    def view(self, *lines):
        return Memory(self.world, self.state, set(), [
            {"role": "user" if line.startswith("I ") else "assistant", "content": line}
            for line in lines])

    def test_scene_excerpts_stop_at_travel_and_skip_rejections(self):
        messages = [dict(role="assistant",content=s) for s in
                    ("Earlier exchange", "Arrive", "Private refusal", "He nods.")]
        turns = [[{"status":"narrative_only"}], [{"status":"blocked"}],
                 [{"command":{"type":"move"}}], [{"scene_note":"Old room"}]]
        self.assertEqual(scene_history(messages,turns),["He nods."])
        self.assertEqual(len(scene_history(messages*4,[[{}]]*16)),WINDOW//2)

    def test_unresolved_inventory_and_stale_totals_do_not_return_as_context(self):
        messages = [dict(role="assistant", content="The room is quiet."),
                    dict(role="user", content="I collect the ribbon."),
                    dict(role="assistant", content="You pocket the ribbon.")]
        turns = [[{"status":"narrative_only", "unresolved_effects":["Collect ribbon"]}]]
        self.assertEqual(local_history(messages, turns), messages[:1])
        self.assertEqual(scene_history(messages, turns), [])
        self.state.update(health=96, max_health=100)
        summary = "You hit the wall. You lost 1 HP, bringing your health to 95/100. A bell rings."
        self.assertEqual(self.view().filter_summary(summary), "You hit the wall. A bell rings.")

    def test_merge_and_visibility(self):
        view = self.view("The wooden sword is dry. The cache is red. The guard is cold.",
                         "The sword is wet. The sword's grip is slippery. The wooden wall is cold.",
                         "I insist the sword is red.", "There is no blue sword.")
        self.assertEqual(view.facts, {
            "sword": dict(material="steel", enchanted=False, owner="player",
                          grip_texture="slippery", moisture="wet"),
            "wall": dict(material="stone", temperature="cold")})
        self.assertFalse(view.consistent_with_backend("The wooden sword is wet."))
        self.assertTrue(view.consistent_with_backend("The sword is dry."))
        self.assertEqual(view.sources["wall"], dict(material="backend", temperature="narration"))

    def test_expiry_and_saved_properties(self):
        self.state["objects"] = {"stool": dict(location="room", condition="intact",
                                               material="wood", properties={"colour": "red"})}
        text = "The stool is wet."
        view = self.view(text, *(["Silence."] * WINDOW))
        self.assertEqual(view.filter_summary(text + " Silence."), "Silence.")
        self.assertEqual(view.facts["stool"], dict(material="wood", condition="intact", colour="red"))
