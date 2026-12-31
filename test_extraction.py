"""Run the dynamic collection path with model fixtures and isolated saves."""
import os
from unittest import TestCase
from unittest.mock import patch

import engine
import objects
import rules
import test_app
import test_dynamic_items
from relationships import assign_item


def request(source, name, material, **options):
    return dict(type="extract", source=source, name=name, material=material, **options)


class ExtractionTurns(TestCase):
    setUp = test_dynamic_items.DynamicItemTests.setUp
    act = test_dynamic_items.DynamicItemTests.act
    narrate = test_dynamic_items.DynamicItemTests.narrate
    describe = test_dynamic_items.DynamicItemTests.describe
    props = test_dynamic_items.DynamicItemTests.props
    reply = test_app.StorytellerTests.reply
    current = test_app.StorytellerTests.current
    turn = test_app.StorytellerTests.turn
    pending_decision = test_app.InterpreterTests.pending_decision

    def proposal(self, text, cmd):
        return self.reply(dict(actions=[dict(label="Gather material", classification="explicit",
                           explanation="Current collection from a local source.", evidence=text, command=cmd)]))

    def play(self, text, cmd, narration, **fields):
        responses = [self.proposal(text, cmd), self.reply(dict(narration=narration, summary=narration, **fields))]
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=responses) as post:
            state = self.act(text)
        self.assertEqual(post.call_count, 2)
        self.assertIn("Use extract", post.call_args_list[0].kwargs["json"]["messages"][0]["content"])
        return state

    def test_new_yield_from_authored_feature_reloads_and_can_be_given(self):
        state = self.play("I scrape some rust from the rusted bar into my hand and keep it.",
                          request("rusted_bar", "pinch of rust flakes", "rust"),
                          "You gather a pinch of rust flakes. The rat hands you a pouch.",
                          new_items=[dict(name="pouch", placement="player")])
        key = "pinch_of_rust_flakes"
        self.assertEqual(state["inventory"], [key])
        self.assertEqual(self.current()["state"], state)
        self.assertEqual(self.reg.get_property(key, "extracted_from"), "rusted_bar")
        self.assertNotIn("rusted_bar", state["item_owners"])
        self.assertEqual(self.game["journal"]["turns"][0]["entries"][0]["text"],
                         "Pinch of rust flakes added to inventory.")
        self.assertFalse(self.act("Give the pinch of rust flakes to the rat")["inventory"])
        self.assertIn(key, self.reg.incoming("pipkin", "owned_by"))

    def test_soft_source_becomes_a_worn_object_then_yields_a_different_item(self):
        state = self.describe("cell", ("A linen shirt rests near the door.",
                                       dict(name="shirt", material="linen", position="near the door")))
        self.assertFalse(state["objects"])
        first = self.play("I tear a narrow strip of linen from the shirt.",
                          request("shirt", "narrow linen strip", "linen"),
                          "You tear off a narrow linen strip.")
        self.assertEqual(first["inventory"], ["narrow_linen_strip"])
        self.assertEqual(first["item_owners"]["shirt"], "floor")
        self.assertEqual(self.reg.get_property("shirt", "wear"), "worn")
        self.assertNotIn("shirt", self.props("cell"))
        self.assertIn("Shirt is now worn.", [e["text"] for e in self.game["journal"]["turns"][0]["entries"]])
        self.act("Pick up the shirt")
        second = self.play("I unravel a thread from the hem of the shirt.",
                           request("shirt", "thread from the hem", "linen", cost="wear"),
                           "You have the thread, though the shirt now hangs by a few stitches.")
        self.assertEqual(second["inventory"], ["narrow_linen_strip", "shirt", "thread_from_the_hem"])
        self.assertEqual(self.reg.get_property("shirt", "wear"), "fragile")

    def test_consumption_waits_for_confirmation_and_updates_registry(self):
        original = self.narrate("The rat hands you a hemp cord.",
                                [dict(name="hemp cord", material="hemp", placement="player")])
        text = "I unravel the entire hemp cord and keep the fibers."
        proposal = self.proposal(text, request("hemp_cord", "bundle of fibers", "hemp", cost="consume"))
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=[proposal, self.reply()]):
            preview = self.turn(text).json()
            self.assertEqual(preview["state"], original)
            pending = preview["pending_action"]
            self.assertEqual(pending["status"], "awaiting_confirmation")
            response = self.pending_decision(pending["id"])
        self.assertEqual(response.status_code, 200, response.text[:250])
        result = response.json()
        self.assertEqual(result["state"]["inventory"], ["bundle_of_fibers"])
        self.assertNotIn("hemp_cord", result["state"]["objects"])
        self.assertEqual(self.reg.get_property("hemp_cord", "owner"), "consumed")
        self.assertNotIn("hemp_cord", self.reg.incoming("player", "owned_by"))
        self.assertIn("Hemp cord used up.", [e["text"] for e in result["journal"]["turns"][0]["entries"]])

    def test_narration_failure_leaves_no_item_or_wear(self):
        original = self.narrate("The rat hands you a linen rag.",
                                [dict(name="linen rag", material="linen", placement="player")])
        text = "I tear a strip from the rag."
        proposal = self.proposal(text, request("linen_rag", "strip of linen", "linen", cost="wear"))
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=[proposal, self.reply(status=429)]):
            self.assertEqual(self.turn(text).status_code, 502)
        self.assertEqual(self.current()["state"], original)
        self.assertNotIn("strip_of_linen", self.reg.incoming("player", "owned_by"))

    def test_two_requests_use_their_own_words(self):
        self.narrate("The rat hands you a linen rag. The rat hands you a knife.",
                     [dict(name="linen rag", material="linen", placement="player"),
                      dict(name="knife", material="steel", placement="player")])
        attempts = [
            ("I cut a strip from the rag with my knife", request("linen_rag", "strip of linen", "linen", tool="knife")),
            ("I scrape rust from the rusty bar by hand", request("rusted_bar", "rust dust", "rust")),
        ]
        proposal = self.reply(dict(actions=[
            dict(label="Gather", classification="explicit", evidence=text, command=cmd,
                 explanation="Collect a small sample.") for text, cmd in attempts]))
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=[proposal, self.reply()]):
            state = self.act(". ".join(text for text, _ in attempts))
        self.assertEqual(state["inventory"][-2:], ["strip_of_linen", "rust_dust"])
        self.assertEqual(self.reg.get_property("linen_rag", "wear"), "worn")


class ExtractionRules(TestCase):
    def setUp(self):
        self.state = rules.upgrade_state(engine.WORLD["initial_state"])

    def carry(self, name, material):
        key = objects.item_key(name)
        prop = objects.Prop(name=name, material=material).model_dump()
        self.state["objects"][key] = objects.prop_record(key, prop, self.state, "narration")
        assign_item(self.state, key, "player")

    def resolve(self, *commands, text, **scene):
        return rules.resolve_commands(self.state, list(commands), dict(engine.WORLD, **scene), action=text)

    def test_material_from_local_prose_without_a_catalog_entry(self):
        cmd = request("rosemary", "fragrant sprig", "rosemary")
        text = "I pinch off a fragrant sprig of rosemary."
        prose = "A rosemary plant grows in a crack."
        result = self.resolve(cmd, text=text, _recent_narration=[prose])
        self.assertEqual(result.state["inventory"], ["fragrant_sprig"])
        for scene in (dict(_recent_narration=[]), dict(_recent_narration=['"A rosemary plant grows here."']),
                      dict(_recent_narration=[prose, "The rosemary is gone."]),
                      dict(_recent_narration=[prose], _player_introduced={"rosemary"})):
            self.assertEqual(self.resolve(cmd, text=text, **scene).state, self.state)

    def test_infer_an_unrecorded_material_and_preserve_a_worn_source(self):
        result = self.resolve(request("willow", "forked twig", "wood"),
                              text="I take a forked twig from the willow.",
                              _recent_narration=["A willow grows beside the path."])
        self.assertEqual(result.state["inventory"], ["forked_twig"])
        result = self.resolve(request("shirt", "sleeve scrap", "linen"),
                              text="I tear a scrap from the sleeve of my shirt.",
                              _recent_narration=["You are wearing a linen shirt."])
        self.assertEqual(result.state["inventory"], ["shirt", "sleeve_scrap"])
        self.assertEqual(result.state["objects"]["shirt"]["properties"]["wear"], "worn")

    def test_wrong_source_material_ownership_and_equipment(self):
        self.carry("wool scarf", "wool")
        self.carry("spoon", "wood")
        for cmd, text in (
            (request("absent_bush", "twig", "wood"), "I snap a twig off the bush."),
            (request("middle_bar", "red flakes", "rust"), "I scrape rust from the middle bar."),
            (request("rusted_bar", "silver key", "rust"), "I get a silver key from the rusty bar."),
            (request("rusted_bar", "iron shard", "iron"), "I snap iron off the rusted bar."),
            (request("player", "blue feather", "feather"), "I remove my feather."),
            (request("player", "steel knife", "hair"), "I get a knife from my hair."),
            (request("wool_scarf", "silk thread", "silk"), "I draw silk from my scarf."),
            (request("wool_scarf", "wool strip", "wool", tool="spoon"), "I cut a strip off my scarf."),
            (request("wool_scarf", "wool strip", "wool", tool="knife"), "I cut a strip off my scarf."),
            (request("wool_scarf", "wool strip", "wool"), "I cut a strip off my scarf."),
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.resolve(cmd, text=text).state, self.state)
        self.carry("knife", "steel")
        cmd = request("wool_scarf", "wool strip", "wool", tool="knife")
        text = "I cut a wool strip from my scarf."
        self.assertIn("wool_strip", self.resolve(cmd, text=text).state["inventory"])
        assign_item(self.state, "wool_scarf", "guard")
        self.assertEqual(self.resolve(cmd, text=text).state, self.state)
        assign_item(self.state, "wool_scarf", "floor")
        self.state["floor_locations"]["wool_scarf"] = "watchroom"
        self.assertEqual(self.resolve(cmd, text=text).state, self.state)

    def test_liquid_needs_a_held_vessel(self):
        cmd = request("floor_channel", "puddle water", "water")
        text = "I collect water from the puddle."
        self.assertEqual(self.resolve(cmd, text=text).state, self.state)
        self.carry("tin cup", "tin")
        result = self.resolve(dict(cmd, container="tin_cup"), text=text)
        self.assertEqual(result.state["objects"]["puddle_water"]["properties"]["container"], "tin_cup")

    def test_no_duplicate_sample_or_partial_batch(self):
        cmd = request("player", "wisp of hair", "hair")
        text = "I gather a wisp of my hair."
        again = dict(cmd, name="another hair")
        first = self.resolve(cmd, text=text)
        self.assertEqual(first.state["inventory"], ["wisp_of_hair"])
        self.assertEqual(self.resolve(cmd, again, text=text).state, self.state)
        self.carry("handkerchief", "cotton")
        cut = request("handkerchief", "cotton strip", "cotton", cost="wear")
        result = self.resolve(cut, dict(type="pickup", target="moon"), text="I tear my handkerchief.")
        self.assertEqual(result.state, self.state)
        self.assertFalse(result.events)
