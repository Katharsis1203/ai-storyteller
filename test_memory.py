import unittest

from memory import Memory, WINDOW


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

    def test_merge_and_visibility(self):
        view = self.view("The wooden sword is dry. The cache is red. The guard is cold.",
                         "The sword is wet. The sword's grip is slippery. The wooden wall is cold.",
                         "I insist the sword is red.", "There is no blue sword.")
        self.assertEqual(view.facts, {
            "sword": dict(material="steel", enchanted=False, owner="player",
                          grip_texture="slippery", moisture="wet"),
            "wall": dict(material="stone", temperature="cold")})
        self.assertEqual(view.sources["wall"], dict(material="backend", temperature="narration"))

    def test_expiry_and_saved_properties(self):
        self.state["objects"] = {"stool": dict(location="room", condition="intact",
                                               material="wood", properties={"colour": "red"})}
        text = "The stool is wet."
        view = self.view(text, *(["Silence."] * WINDOW))
        self.assertEqual(view.filter_summary(text + " Silence."), "Silence.")
        self.assertEqual(view.facts["stool"], dict(material="wood", condition="intact", colour="red"))
