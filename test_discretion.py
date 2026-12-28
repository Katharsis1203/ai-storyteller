import unittest

import engine
from memory import Memory
from rules import resolve_commands


class DiscretionTests(unittest.TestCase):
    def setUp(self):
        self.world = engine.WORLD
        self.state = dict(self.world["initial_state"], inventory=["loose_brick"],
                          item_owners={"loose_brick":"player"}, flags={})
        self.throw = dict(type="throw", item="loose_brick", target="door")

    def resolve(self, command, quote, *, action=None, **fields):
        proposal = dict(affected_outcome="force", direction="increase", magnitude="moderate",
                        basis="technique", evidence=quote, justification="Better weight transfer.")
        proposal.update(fields)
        return resolve_commands(self.state, [command], self.world,
                                modifiers=[[proposal]], action=action or quote)

    def test_bounded_throw(self):
        prep = "I turn my hips into the release"
        for quote, options in [
            (prep, dict(action="I throw the brick.")),
            (prep, dict(action="I never do this. "+prep)),
            (prep, dict(magnitude="slight")),
            (prep, dict(required_resource="sling")),
            ("I run 20 paces", dict(basis="run_up")),
            ("I throw the brick", {}),
            (prep, dict(action="I throw the brick. Then " + prep)),
        ]:
            with self.subTest(quote=quote, options=options):
                result = self.resolve(self.throw, quote, **options)
                self.assertEqual(result.chains[0]["outputs"]["force"], 2)
        result = self.resolve(dict(self.throw, effort="maximum"), prep)
        self.assertEqual(result.chains[0]["outputs"]["force"], 3)
        self.assertFalse(result.chains[0]["force_review"]["checks"][0]["accepted"])

    def test_fact_grounding(self):
        prop = dict(subject="floor", property="texture", value="slippery")
        for hard, soft, expected in [({}, "slippery", 1), ({"texture":"slippery"}, "", 1),
                                     ({"texture":"rough"}, "slippery", 2), ({}, "", 2)]:
            scene = dict(engine.WORLD, entity_facts={"floor":hard})
            memory = Memory(scene, self.state, set(), [dict(role="assistant",content="The floor is "+soft+".")])
            self.world = dict(scene, _facts=memory.facts)
            result = self.resolve(self.throw, "I throw the brick", basis="fact", fact=prop,
                                  direction="decrease", justification="Unstable footing.")
            self.assertEqual(result.chains[0]["outputs"]["force"], expected)

    def test_prepared_pull(self):
        cmd = dict(type="apply_force", target="rusted_bar", method="pull", effort="maximum")
        action = ("i limber up, prepare my self to pull as strong as possible and try once more, "
                  "using both arms this time and pulling")
        for evidence, expected in [
            (["i limber up", "using both arms"], 3),
            ("using both arms", 3),
            (["i limber up", "using both arms for maximum effort"], 2),
            (["using both arms", "i limber up"], 2),
            (["using both arms", "using both arms"], 2),
            ("as strong as possible", 2),
        ]:
            with self.subTest(evidence=evidence):
                result = self.resolve(cmd, evidence, action=action, magnitude="significant")
                self.assertEqual(result.outcomes[0]["assessment"]["force"], expected)
                self.assertEqual(result.state["item_owners"].get("rusted_bar") == "floor", expected == 3)

    def test_paraphrased_technique(self):
        cmd = dict(type="apply_force", target="rusted_bar", method="pull")
        prep = "bracing against the door with both arms"
        action = ("i brace myself against the door and try again to pull the rusted bar, "
                  "pulling with all my effor with both arms")
        for text, expected in [
            (action, 3),
            (action.replace("both arms", "one arm"), 2),
            (action.replace("brace", "do not brace"), 2),
            (action.replace("brace", "remember bracing"), 2),
            (action.replace("door and", "door. Then"), 2),
            ("I pull the bar with both arms", 2),
        ]:
            with self.subTest(text=text):
                result = self.resolve(cmd, prep, action=text)
                self.assertEqual(result.outcomes[0]["assessment"]["force"], expected)
        result = self.resolve(cmd, prep, action=action, required_resource="rope")
        self.assertEqual(result.outcomes[0]["assessment"]["force"], 2)
        injury = dict(type="injury", cause="impact", surface="floor", severity="minor")
        result = self.resolve(injury, "tucking and rolling", action="I tuck my chin and roll",
                              direction="decrease", affected_outcome="player_damage")
        self.assertEqual(result.state["health"], 98)

    def test_body_mechanics_and_damage(self):
        cmd = dict(type="apply_force", target="rusted_bar", method="pull")
        prep = "I drop my full weight backwards"
        result = self.resolve(cmd, prep, action=prep+" as I pull the bar.")
        self.assertEqual(result.outcomes[0]["assessment"]["force"], 3)
        self.assertEqual(result.state["floor_locations"]["rusted_bar"], "cell")
        result = self.resolve(cmd, "I brace against the door", action="I brace against the door and pull.")
        self.assertEqual(result.outcomes[0]["force_review"]["adjustment"], 1)
        injury = dict(type="injury", cause="impact", surface="floor", severity="minor")
        result = self.resolve(injury, "I tuck and roll", direction="decrease",
                              affected_outcome="player_damage", justification="Spread impact.")
        self.assertEqual(result.state["health"], 98)
