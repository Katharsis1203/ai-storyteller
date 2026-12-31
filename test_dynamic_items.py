import os
from unittest import TestCase
from unittest.mock import patch

import engine
import objects
import rules
import test_app
import test_registry
import test_zone
from registry import Registry


class DynamicItemTests(TestCase):
    act = test_zone.SevenLocksTests.act

    def setUp(self):
        test_registry.RegistryTests.setUp(self)
        self.game = self.client.post("/api/games?start=devoted").json()
        self.reg = Registry(self.db,"cell",self.game["id"])

    def narrate(self, text, proposals):
        response = test_app.StorytellerTests.reply(self,dict(narration=text,summary=text,new_items=proposals))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[response]) as post:
            result = self.act("/wait")
        self.assertEqual(post.call_count,1)
        return result

    def test_personal_sample_uses_pickup_and_survives_transfer(self):
        action = "i pull out a patch of my hair and add it to my inventory"
        reply = test_app.StorytellerTests.reply(self, dict(
            narration="You gather a tuft of hair and hold it.", summary="A tuft of hair collected."))
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", side_effect=[reply]) as post:
            state = self.act(action)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(self.game["last_changes"]["outcomes"][0]["command"]["type"], "pickup")
        self.assertEqual(state["inventory"], ["tuft_of_hair"])
        self.assertEqual(state["item_owners"]["tuft_of_hair"], "player")
        self.assertEqual(self.reg.get_property("tuft_of_hair", "material"), "hair")
        self.assertEqual(self.game["journal"]["turns"][0]["entries"][0]["text"],
                         "Tuft of hair added to inventory.")
        self.assertEqual(self.act("I pluck a strand of my own hair and keep it."), state)
        given = self.act("Give the tuft of hair to the rat")
        self.assertEqual(given["inventory"], [])
        self.assertIn("tuft_of_hair", self.reg.incoming("pipkin", "owned_by"))
        self.assertNotEqual(given["item_owners"]["tuft_of_hair"], "pipkin")

    def test_personal_material_requires_a_real_source_and_an_immediate_action(self):
        for text in ("I pull my hair", "I might pull out a patch of my hair",
                     "I do not pluck my hair", "I pluck the rat's hair",
                     '"I pull out my hair"', "I take my key", "I pull out my gold"):
            self.assertIsNone(objects.personal_sample(text, engine.WORLD), text)
        world = dict(engine.WORLD, personal_materials={"plumage":"feather"})
        state = self.game["state"]
        command = dict(type="pickup", target="feather")
        result = rules.resolve_commands(state, [command], world, action="I pluck a piece of my plumage.")
        self.assertEqual(result.state["inventory"], ["feather"])
        self.assertIsNone(objects.personal_sample("I pluck my hair.", world))
        invented = dict(type="pickup", target="tuft_of_hair", discovery=dict(name="tuft of hair"))
        result = rules.resolve_commands(state, [invented], engine.WORLD, action="I imagine plucking my hair.")
        self.assertEqual(result.state, state)

    def test_unresolved_inventory_claim_cannot_survive_narration_or_promotions(self):
        text = "I conjure a ribbon and add it to my inventory."
        reply = test_app.StorytellerTests.reply
        first = reply(self, {"actions":[dict(label="Conjure ribbon", evidence=text,
            classification="unsupported", explanation="Cannot conjure an item.", command=None)]})
        second = reply(self, dict(narration="You slip the ribbon into the pocket of your shirt, noting its presence in your inventory.",
                                  summary="Ribbon added to inventory.",
                                  new_items=[dict(name="ribbon",placement="player")]))
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx,"post",side_effect=[first,second]):
            state = self.act(text)
        self.assertEqual(state["inventory"], [])
        self.assertNotIn("ribbon", state["objects"])
        self.assertNotIn("pocket", self.game["messages"][-1]["content"])
        self.assertNotIn("added to inventory", self.game["summary"])
        self.assertFalse(self.game["journal"]["turns"])

    def test_introduce_pickup_carry_give(self):
        self.act("Pray to Vesper and leave the cell")
        self.act("Go to the watchroom")
        item = dict(name="saffron bun",material="bread",placement="floor")
        result = self.narrate("The guard places a saffron bun on the floor.",[item,item])
        self.assertEqual(result["floor_locations"],{"saffron_bun":"watchroom"})
        self.assertEqual(self.game["last_changes"]["outcomes"][-1]["command"]["type"],"introduce_item")
        self.assertEqual(self.reg.get_property("saffron_bun","material"),"bread")
        self.assertEqual(self.act("Pick up the saffron bun")["inventory"],["saffron_bun"])
        self.act("Go to the corridor")
        self.act("Go to the cell")
        state = self.act("I give the saffron bun to the rat.")
        self.assertFalse(state["inventory"])
        self.assertIn("saffron_bun",self.reg.incoming("pipkin","owned_by"))
        self.assertFalse(self.act("Pick up the saffron bun")["inventory"])

    def test_floor_proposal_and_short_pickup(self):
        text = "He pulls out a modest wedge of cheese, placing it on the stone floor before you."
        state = self.narrate(text,[dict(name="cheese wedge",material="dairy",placement="floor")])
        self.assertEqual(state["item_owners"],{"cheese_wedge":"floor"})
        held = self.act("pick up the cheese from the floor")
        self.assertEqual(held["inventory"],["cheese_wedge"])
        self.assertEqual(held["objects"]["cheese_wedge"]["material"],"dairy")
        self.assertEqual(self.act("Pick up the wedge of cheese")["inventory"],["cheese_wedge"])

    def test_indirect_floor_recovery(self):
        self.narrate("He pulls out a roll of linen, setting it on the ground before you.",[])
        self.assertEqual(self.act("Pick up the linen from the ground")["inventory"],["linen"])
        state = self.narrate("He imagines a bar of soap, placing it on the floor.",
                             [dict(name="soap bar")])
        self.assertNotIn("soap_bar",state["objects"])

    def test_legacy_recovery_and_rejection(self):
        self.narrate("He says, \u201cHere you go,\u201d and places the cheese on the stone floor.",[])
        self.assertEqual(self.act("I pick up the cheese")["inventory"],["cheese"])
        state = self.narrate("A brass key and a baton lie on the floor. There is no fig on the floor.",
                              [dict(name="brass key"),dict(name="baton"),dict(name="fig")])
        self.assertEqual(list(state["objects"]),["cheese"])
        self.assertEqual(self.act("Throw the cheese at the wall")["item_owners"]["cheese"],"floor")

    def test_old_situation_format_creates_only_a_grounded_prop(self):
        response = test_app.StorytellerTests.reply(self,dict(
            narration="He says, \u201cHere you go,\u201d and places the cheese on the stone floor between you.",
            summary="Cheese on floor.",
            situation_updates=[dict(operation="add",entities=["cheese_piece"],
                                    detail="A wedge of cheese now rests on the floor in the watchroom."),
                               dict(operation="add",entities=["apple"],detail="An apple rests on the floor.")]))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",return_value=response):
            state = self.act("/wait")
        self.assertEqual(state["item_owners"],{"cheese":"floor"})
        self.assertEqual(self.act("Pick up the cheese")["inventory"],["cheese"])

    def test_direct_gift_and_rollback(self):
        state = self.narrate("The rat hands you a blue ribbon.",[dict(name="blue ribbon",placement="player")])
        self.assertEqual(state["inventory"],["blue_ribbon"])
        world = dict(engine.WORLD,_local_prose=["A comb lies on the floor."])
        result = rules.resolve_commands(state,[dict(type="pickup",target="comb"),
                                               dict(type="pickup",target="moon")],world)
        self.assertFalse(result.events)
        self.assertEqual(result.state,state)

    def props(self, room):
        import situation
        return {row["prop"]["name"]:row["prop"] for row in
                situation.recall(self.db,self.game["id"],{room}) if "prop" in row}

    def describe(self, room, *entries):
        notes = [dict(operation="add",entities=[room],detail=text,prop=prop) for text,prop in entries]
        text = " ".join(note["detail"] for note in notes)
        response = test_app.StorytellerTests.reply(self,dict(
            narration=text,summary=text,situation_updates=notes))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[response]):
            return self.act("/wait")

    def test_incidental_floor_item(self):
        state = self.narrate("A bobbin rests on the floor.",[dict(name="bobbin",material="wood")])
        self.assertFalse(state["objects"])
        self.assertIn("bobbin",self.props("cell"))

    def test_cell_constraints(self):
        self.describe("cell",("A chair stands nearby.",dict(name="chair",material="wood")),
                      ("A rag lies nearby.",dict(name="rag",material="cloth")))
        self.assertEqual(list(self.props("cell")),["rag"])

    def test_search_and_collect(self):
        import main
        state = self.game["state"]
        def search(name,action):
            cmd = dict(type="pickup",target=name,discovery=dict(name=name,material="cloth"))
            return rules.resolve_commands(state,[cmd],main.WORLDS["cell"],action=action).state
        self.assertEqual(search("rag","I search for a rag and take it.")["inventory"],["rag"])
        self.assertFalse(search("rag","I conjure a rag.")["inventory"])
        self.assertFalse(search("chair","I search for a chair and take it.")["inventory"])
        self.assertFalse(search("baton","I search for a baton and take it.")["inventory"])

    def test_watchroom_scenery(self):
        import main
        self.act("Pray to Vesper and leave the cell")
        self.act("Go to the watchroom")
        state = self.describe("watchroom",
            ("A ceramic mug rests on the desk.",dict(name="mug",material="ceramic",position="on the desk")),
            ("The oak desk looks worn.",dict(name="desk",material="oak",size="large",condition="worn")))
        self.assertFalse(state["objects"])
        props = self.props("watchroom")
        self.assertEqual(set(props),{"desk","mug"})
        world = dict(main.WORLDS["watchroom"],_props=props)
        def resolve(**command):
            return rules.resolve_commands(state,[command],world).state
        self.assertFalse(resolve(type="apply_force",target="desk",method="strike")["objects"])
        broken = resolve(type="apply_force",target="desk",method="charge")
        self.assertEqual(broken["objects"]["desk"]["condition"],"broken")
        moved = resolve(type="reposition",target="mug",relation="under",destination="desk")
        self.assertEqual(moved["objects"]["mug"]["properties"]["position"],"under the desk")
        self.act("Go to the corridor")
        self.act("Go to the watchroom")
        held = self.act("Pick up the mug")
        self.assertEqual(held["inventory"],["mug"])
        self.assertNotIn("position",held["objects"]["mug"]["properties"])
        self.assertEqual(list(self.props("watchroom")),["desk"])

    def test_unstructured_delivery_and_continuity(self):
        self.act("Pray to Vesper and leave the cell")
        self.act("Go to the watchroom")
        text = ("The warden slides his hand into the drawer behind the duty board, "
                "pulls out a modest wedge of cheese, and passes it to you. He offers a tired grin.")
        state = self.narrate(text,[])
        self.assertEqual(state["inventory"],["cheese"])
        self.narrate("The cheese rests on the floor.",[])
        self.assertIn("You have the cheese.", self.game["messages"][-1]["content"])
        self.assertEqual(self.game["state"]["inventory"],["cheese"])
        self.act("Go to the corridor")
        self.act("Go to the cell")
        self.assertFalse(self.act("I give the cheese to the rat.")["inventory"])

    def test_no_imaginary_gifts(self):
        text = ('"He hands you a plum," the rat says. If he gives you a pear, take it. '
                'He gives you a smile. He hands you a brass key. He almost hands you a book.')
        self.assertFalse(self.narrate(text,[])["objects"])

    def test_new_npc_gift_and_floor_recovery(self):
        state = self.narrate("A visitor hands the rat a thimble.",
                             [dict(name="thimble",placement="npc",recipient="person_4")])
        self.assertEqual(state["item_owners"],{"thimble":"person_4"})
        state = self.narrate("The rat sets a pebble on the floor.",[])
        self.assertEqual(state["floor_locations"],{"pebble":"cell"})

    def test_summary_wrapper(self):
        self.assertEqual(engine.NarratedTurn(narration="Hi",summary={"scene_note":"All quiet."}).summary,"All quiet.")
        nested = dict(scene_note="The bolt slides back.",next_move="player",
                      situation_updates=[dict(operation="update",id="door",detail="state=open"),
                                         dict(operation="add",entities=["cell"],detail="Light spills in.")],
                      new_items=[dict(name="coin")],inventory=["coin"])
        turn = engine.NarratedTurn(narration="The door opens.",summary=nested)
        self.assertEqual(turn.summary,"The bolt slides back.")
        self.assertEqual(turn.scene_note,turn.summary)
        self.assertEqual([u.detail for u in turn.situation_updates],["Light spills in."])
        self.assertFalse(turn.new_items)
        turn = engine.NarratedTurn(narration="Hi",summary=dict(nested,text="The cell is open."),
                                   scene_note="Original note.",situation_updates=[])
        self.assertEqual(turn.summary,"The cell is open.")
        self.assertEqual(turn.scene_note,"Original note.")
        self.assertFalse(turn.situation_updates)
        for invalid in ({"scene_note":42},{"text":" "},{"summary":"x"*1801}):
            with self.assertRaises(ValueError):
                engine.NarratedTurn(narration="Hi",summary=invalid)

    def test_warden_decision_precedes_narration(self):
        self.act("Pray to Vesper and leave the cell")
        self.act("Go to the watchroom")
        action = "The warden retrieves cheese for the big guy and hands it to me."
        reply = test_app.StorytellerTests.reply
        def exchange(cmd,prose):
            candidate = dict(label="Exchange", classification="explicit", evidence=action,
                             explanation="NPC chooses independently.",command=cmd)
            responses = [reply(self,dict(actions=[candidate])),reply(self,dict(
                narration=prose,summary=prose,new_items=[dict(name="apple",placement="player")]))]
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx,"post",side_effect=responses) as post:
                state = self.act(action)
            self.assertEqual(post.call_count,2)
            return state
        cmd = dict(type="social",actor="renn",response="express",subject="cheese",
                   decision="accepted",intent="Feed the rat",
                   request=dict(type="give",item="cheese",discovery=dict(name="cheese",material="food")))
        self.assertFalse(exchange(dict(cmd,decision="refused"),"He hands you an apple.")["inventory"])
        state = exchange(dict(cmd,response="permit"),"The warden refuses to provide cheese.")
        self.assertEqual(state["inventory"],["cheese"])
        self.assertIn("cheese",self.game["messages"][-1]["content"])
        self.assertNotIn("refuses",self.game["messages"][-1]["content"])
        self.assertEqual(self.game["last_changes"]["outcomes"][0]["fulfillment"],"completed")

    def test_transfers(self):
        import main
        state = self.narrate("The rat places a spool on the floor.",[dict(name="spool")])
        world = dict(main.WORLDS["cell"])
        import zone
        state["actor_locations"] = {"pipkin":"cell"}
        rat = next(zone.actors(world,state))
        world["npcs"] = [rat,dict(rat,id="visitor",name="Visitor",location="cell")]
        def give(source,target):
            return dict(type="give",source=source,item="spool",target=target)
        steps = [give("floor",rat["id"]),give(rat["id"],"visitor"),give("visitor","player")]
        self.assertEqual(rules.resolve_commands(state,steps[1:],world).state,state)
        self.assertEqual(rules.resolve_commands(state,steps+[give("player","absent")],world).state,state)
        result = rules.resolve_commands(state,steps,world)
        self.assertEqual(result.state["inventory"],["spool"],result.outcomes)
        self.assertFalse(result.state.get("floor_locations"))
