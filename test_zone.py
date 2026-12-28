import json
import os
import test_app
from unittest import TestCase
from unittest.mock import patch

import engine
import main
import test_registry
from registry import import_world


class SevenLocksTests(TestCase):
    setUp = test_registry.RegistryTests.setUp

    def act(self, text):
        response = self.client.post(f"/api/games/{self.game['id']}/turn",
                                    json={"revision":self.game["revision"],"action":text})
        self.assertEqual(response.status_code,200,response.text[:200])
        self.game=response.json()
        self.assertIsNone(self.game["pending_action"])
        return self.game["state"]

    def escape_cell(self):
        for text in ("Feel along the door","Examine the lower hinge","Pull the hinge pin",
                     "I brace my foot against the door and pull the rusted bar.",
                     "Pick up the rusted bar","Pry the door open","Go to the corridor"):
            self.assertNotIn(text,self.game["surroundings"])
            self.act(text)
        self.assertEqual(self.game["state"]["location"],"corridor")

    def test_per_npc_introductions(self):
        self.escape_cell()
        self.act("Talk to the prisoner")
        self.assertFalse(self.registry.get_property("mara","acquainted"))
        self.assertNotIn("mara",json.dumps(self.game).lower(), "unintroduced prisoner leaked")
        self.act("Ask the prisoner her name")
        self.assertTrue(self.registry.get_property("mara","acquainted"))
        self.assertIn("Mara", self.game["messages"][-1]["content"])
        self.act("Go to the watchroom")
        self.act("Talk to the guard")
        self.assertFalse(self.registry.get_property("renn","acquainted"))
        self.assertNotIn("renn",json.dumps(self.game).lower())
        self.assertNotIn("renn", self.client.get(f"/api/games/{self.game['id']}/debug-report").text.lower())
        self.act("Go to the corridor")
        self.assertIn("Mara"," ".join(self.game["surroundings"]))
        other = self.client.post("/api/games").json()
        self.assertFalse(test_registry.Registry(self.db,"cell",other["id"]).get_property("mara","acquainted"))
        self.assertTrue(main.read_game(self.game["id"])["state"]["npc_state"]["mara"]["acquainted"])

    def test_hidden_identity_at_narration_boundary(self):
        self.escape_cell()
        self.act("Go to the watchroom")
        reply = test_app.StorytellerTests.reply
        action = "I ask the guard his name"
        for response in ("refuse", "introduce"):
            cmd = dict(type="social",actor="renn",response=response)
            candidate = dict(label="Renn",evidence=action,classification="explicit",
                             explanation="Address Warden Renn",command=cmd)
            text = "Renn folds his arms." if response=="refuse" else "He nods."
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"),patch.object(
                    engine.httpx,"post",side_effect=[reply(self,{"actions":[candidate]}),
                    reply(self,dict(narration=text,summary=text))]) as post:
                self.act(action)
            prompt=json.dumps(post.call_args.kwargs["json"]["messages"]).lower()
            if response=="refuse":
                self.assertNotIn("renn",prompt)
                self.assertNotIn("renn",json.dumps(self.game).lower())
                self.assertIn("warden",self.game["messages"][-1]["content"].lower())
            else:
                self.assertIn("Warden Renn",self.game["messages"][-1]["content"])
                self.assertIn("warden renn",prompt)
                self.assertTrue(self.registry.get_property("renn","acquainted"))
            self.assertNotIn("mara",prompt)

    def test_devotion_is_save_local_and_shortcut_needs_no_model(self):
        self.assertEqual(self.game["shortcuts"], [])
        before = self.game["state"]
        self.assertEqual(self.act("Pray to Vesper"), before)
        self.assertEqual(self.act("Leave the cell")["location"], "cell")
        normal_id = self.game["id"]
        self.game = self.client.post("/api/games?start=devoted").json()
        reg = test_registry.Registry(self.db, "cell", self.game["id"])
        self.assertIn(("devoted","vesper"), reg.get_relationships("player"))
        self.assertNotIn(("devoted","vesper"), self.registry.get_relationships("player"))
        self.assertEqual(self.game["state"]["inventory"], [])
        self.assertEqual(self.game["shortcuts"][0]["label"], "Pray and leave")
        with patch.dict(os.environ,STORYTELLER_MODE="groq"), patch.object(
                engine.httpx,"post", side_effect=AssertionError("Unexpected provider call")):
            state = self.act(self.game["shortcuts"][0]["action"])
        self.assertEqual(state["location"],"corridor")
        self.assertFalse(reg.get_property("door_lock","locked"))
        self.assertTrue(self.registry.get_property("door_lock","locked"))
        self.assertNotIn("door_pried", state["flags"])
        self.assertIn("hinge_pin", reg.incoming("door","attached_to"))
        self.assertIn("rusted_bar", reg.incoming("door","attached_to"))
        self.assertEqual(self.game["shortcuts"], [])
        self.assertEqual(main.read_game(normal_id)["state"],before)
        self.assertEqual(self.act("Go to the cell")["location"], "cell")
        self.assertIn("open doorway"," ".join(self.game["surroundings"]))
        self.assertEqual(self.act("Leave the cell")["location"], "corridor")

    def test_watchroom_arrival_and_challenge(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act(self.game["shortcuts"][0]["action"])
        reply = test_app.StorytellerTests.reply
        wrong = dict(narration="You re-enter the narrow passage you came from.",
                     summary="Location changed from watchroom back to corridor.")
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[reply(self,wrong)]):
            state = self.act("Go to the watchroom")
        self.assertEqual(state["location"], "watchroom")
        self.assertIn("watchroom",self.game["messages"][-1]["content"].lower())
        self.assertNotIn("back to corridor",self.game["summary"])
        text = "I dance and point at the warden to challenge him."
        cmd = dict(type="social",actor="renn",response="express",attitude="hostile",
                   intent="Reject the challenge",player_intent="Provoke the warden")
        candidate = dict(label="Challenge", evidence=text, classification="explicit",
                         explanation="The warden takes offense.",command=cmd)
        prose = "The warden scowls at your final flourish."
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[reply(self,{"actions":[candidate]}),
                reply(self,dict(narration=prose,summary=prose))]):
            after = self.act(text)
        self.assertEqual(self.game["messages"][-1]["content"],prose)
        self.assertEqual(after["health"],state["health"])
        self.assertNotEqual(after["flags"],state["flags"])

    def test_local_review_before_narration(self):
        reply = test_app.StorytellerTests.reply
        for text, classification, verdict in [
            ("i pray to vesper, requesting him to open the door", "flavor", "prayer"),
            ('i pray, whispering "every lock remembers its opening" to vesper, requesting him to open the cell door for me', "flavor", "prayer"),
            ("I tell a story about Vesper", "flavor", "none"),
            ("I praise Vesper for the rain", "flavor", "pry"),
            ("I remember praying to Vesper", "historical", None),
            ("Perhaps I will pray to Vesper", "hypothetical", None),
            ("I do not pray to Vesper", "negated", None),
            ("I hum quietly", "flavor", None),
        ]:
            self.game = self.client.post("/api/games?start=devoted").json()
            candidate = dict(label="Speech", evidence=text, classification=classification,
                             explanation="No mechanical effect")
            responses = [reply(self, {"actions":[candidate]})]
            if verdict:
                responses.append(reply(self, {"target":None if verdict=="none" else verdict}))
            responses.append(reply(self))
            with self.subTest(text=text), patch.dict(os.environ, STORYTELLER_MODE="groq",
                    GROQ_API_KEY="test-only"), patch.object(engine.httpx,"post",side_effect=responses) as post:
                state = self.act(text)
                self.assertEqual(post.call_count,len(responses))
                self.assertEqual(bool(state["flags"].get("unlocked:door_lock")), verdict=="prayer")
                self.assertNotIn("door_pried",state["flags"])
                self.assertEqual(state["location"],"cell")

    def test_one_definition_per_world(self):
        with self.db:
            self.db.execute("INSERT INTO world_entities VALUES ('quay','quay','location','Salt Quay')")
            import_world(self.db,"cell",engine.WORLD)
        self.assertEqual({r[0] for r in self.db.execute("SELECT DISTINCT world_id FROM world_entities")},{"inn","cell"})
        self.assertIn(("exit_to","watchroom"),self.registry.get_relationships("corridor"))

    def test_live_threat_can_get_different_responses(self):
        self.escape_cell()
        self.act("Go to the watchroom")
        action="I threaten the guard."
        for response,health in [("refuse",100),("strike",97)]:
            command=dict(type="social",actor="renn",attitude="hostile",response=response,
                         reason="A nearby threat during a flood.")
            if response=="strike":
                command["tool"]="baton"
            candidate=dict(label="Threat",classification="explicit",evidence=action,
                           explanation="Present threat",command=command)
            reply=test_app.StorytellerTests.reply
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"),patch.object(
                    engine.httpx,"post",side_effect=[reply(self,{"actions":[candidate]}),reply(self)]) as post:
                result=self.act(action)
            self.assertEqual(result["health"],health)
            self.assertTrue(result["flags"]["guard_hostile"])
            self.assertEqual(post.call_count,2)
            messages=post.call_args_list[0].kwargs["json"]["messages"]
            payload=json.loads(messages[1]["content"].split("\n",1)[1])
            self.assertIn("SocialCommand",payload["response_guide"])
            self.assertEqual(payload["catalog"]["social"][0]["equipment"],["baton"])
            self.assertNotIn("demo",payload["catalog"]["social"][0])
            self.assertNotIn("agency",post.call_args.kwargs["json"]["messages"][1]["content"])

    def test_watchroom_attack_and_rejected_replay(self):
        self.act("I pull out the loose brick and pick it up.")
        self.escape_cell()
        self.act("Go to the watchroom")
        throw = dict(type="throw", item="loose_brick", target="Warden Renn")
        strike = dict(type="apply_force", method="strike", target="warden_renn", tool="rusted_bar")
        reply = test_app.StorytellerTests.reply

        def live(action, commands, blocked=False):
            candidates = [dict(label="Action", classification="explicit", evidence=evidence,
                               explanation="Current attack", command=cmd) for evidence, cmd in commands]
            responses = [reply(self, {"actions":candidates})]
            if blocked:
                responses.append(reply(self, dict(narration="Your hand closes on air. The brick lies on the floor.",
                                                  summary="Incorrect claim of another hit.")))
            else:
                responses.append(reply(self))
            with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx, "post", side_effect=responses) as post:
                state = self.act(action)
            self.assertEqual(post.call_count, len(responses))
            return state

        action = "throw the brick at Renn then strike him with the bar"
        state = live(action, [("throw the brick at Renn", throw), ("strike him with the bar", strike)])
        self.assertEqual(state["actor_health"], {"person_1":6})
        self.assertTrue(state["flags"]["guard_hostile"])
        self.assertEqual(state["floor_locations"]["loose_brick"], "watchroom")
        self.assertEqual(state["inventory"], ["rusted_bar"])
        self.assertEqual(self.registry.get_property("renn","health"), 6)
        self.assertIn(("equipped","baton"), self.registry.get_relationships("renn"))
        summary = self.game["summary"]
        rejected = live("throw the brick at Renn", [("throw the brick at Renn", throw)], True)
        self.assertEqual(state, rejected)
        self.assertEqual(summary, self.game["summary"])
        self.assertEqual("Your hand closes on air. The brick lies on the floor.", self.game["messages"][-1]["content"])
        text = "I continue to attack him"
        state = live(text, [(text, strike), (text, dict(strike,target="the guard"))])
        self.assertEqual(state["actor_health"], {"person_1":3})
        self.assertEqual(len(self.game["last_changes"]["outcomes"]),1)
        self.assertEqual(self.registry.get_property("renn","condition"), "unconscious")
        self.assertEqual(self.act("Talk to the guard"), state)
        self.assertIn("brass_key", self.act("Take the key")["inventory"])

    def test_open_social_choices_and_scoped_permission(self):
        self.escape_cell()
        self.act("Go to the watchroom")
        reply = test_app.StorytellerTests.reply

        def exchange(action, **fields):
            command = dict(type="social", actor="renn", reason="Private motive.", **fields)
            candidate = dict(label="Exchange", classification="explicit", evidence=action,
                             explanation="Respond to a challenge.", command=command)
            with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx, "post", side_effect=[reply(self, {"actions":[candidate]}), reply(self)]) as post:
                self.act(action)
            self.assertEqual(post.call_count, 2)
            messages = post.call_args.kwargs["json"]["messages"]
            self.assertNotIn("Private motive.", json.dumps(messages))
            return json.loads(messages[-2]["content"].split("\n", 1)[1])["action_outcomes"][0]

        original = self.game["state"]
        action = "I invite Renn to a dance duel"
        outcome = exchange(action, intent="Accept the challenge", discretionary="Answers with a slow turn.")
        self.assertEqual(outcome["command"]["intent"], "Accept the challenge")
        self.assertEqual(outcome["command"]["discretionary"], "Answers with a slow turn.")
        self.assertEqual(outcome["changes"], {})
        for fields in [dict(response="assist"), dict(response="permit"),
                       dict(response="permit", subject="brass_key")]:
            outcome = exchange(action, **fields)
            self.assertEqual(outcome["command"]["response"], "express")
            self.assertEqual(self.game["state"], original)
        self.assertNotIn("brass_key",self.act("Take the key")["inventory"])
        exchange("I ask Renn for access to the key", response="permit", subject="brass_key")
        self.assertTrue(self.game["state"]["flags"]["guard_allows"])
        exchange(action, response="refuse", subject="brass_key")
        self.assertTrue(self.game["state"]["flags"]["guard_allows"])
        exchange("I ask Renn about the key", response="refuse", subject="brass_key")
        self.assertFalse(self.game["state"]["flags"]["guard_allows"])

    def test_guard_and_rescue(self):
        self.assertEqual(self.act("Leave the cell")["location"],"cell")
        self.escape_cell()
        self.act("Talk to Mara")
        self.assertFalse(self.act("Free Mara")["flags"].get("person_2_free"))
        self.act("Go to the watchroom")
        self.act("Talk to the guard")
        self.assertNotIn("brass_key",self.act("Take the key")["inventory"])
        angry=self.act("Threaten the guard")
        self.assertTrue(angry["flags"]["guard_hostile"])
        self.assertEqual(angry["health"],100)
        self.act("Go to the corridor")
        self.assertTrue(self.act("Go to the watchroom")["flags"]["guard_hostile"])
        self.assertFalse(self.act("Read the ledger")["flags"].get("order_read"))
        self.act("Back down")
        self.act("Read the ledger")
        self.act("Show the guard the flood order")
        self.assertIn("brass_key",self.act("Take the brass key")["inventory"])
        self.act("Go to the corridor")
        self.act("Free Mara")
        self.assertIn("mara",self.registry.get_location_contents("corridor"))
        self.assertNotIn("mara",self.registry.get_location_contents("sluice"))
        self.act("Ask Mara for help")
        self.assertIn("mara",self.registry.get_location_contents("sluice"))
        self.assertNotIn("mara",self.registry.get_location_contents("corridor"))
        self.act("Go to the river gate")
        self.act("Turn the wheel")
        self.assertIn("prisoner",self.game["messages"][-1]["content"].lower())
        self.assertEqual(self.act("Go to the quay")["location"],"quay")
        self.assertEqual(main.read_game(self.game["id"])["state"],self.game["state"])

    def test_chain_room_route_without_bar_or_helper(self):
        self.escape_cell()
        self.act("Go to the river gate")
        self.assertIn("CHAIN ROOM", self.game["messages"][-1]["content"])
        self.act("Go to the chain room")
        self.assertEqual(self.game["state"]["location"], "chain_room")
        scene = self.registry.get_relevant_context(engine.WORLD,self.game["state"],"Look around")
        self.assertEqual(scene["locations"]["chain_room"]["hard_surfaces"], {"floor":"stone","drum":"iron"})
        self.assertEqual([n["id"] for n in scene["npcs"]], ["iven"])
        self.act("Talk to the millwright")
        self.assertIn("door hinge", self.game["messages"][-1]["content"])
        self.assertFalse(self.act("Press the plunger")["flags"].get("secondary_catch"))
        self.act("Go back")
        self.act("Go to the corridor")
        self.act("Go to the cell")
        self.act("Pick up the hinge pin")
        self.act("I throw the rusted bar.")
        self.act("Go to the corridor")
        self.act("Go to the river gate")
        self.assertFalse(self.act("Turn the wheel")["flags"].get("gate_raised"))
        self.act("Go to the chain room")
        state = self.act("Press the plunger")
        self.assertTrue(state["flags"]["secondary_catch"])
        self.assertEqual(state["inventory"], ["hinge_pin"])
        self.assertEqual(self.act("Press the plunger"), state)
        self.assertIn("already engaged",self.game["messages"][-1]["content"])
        self.act("Go back")
        self.assertIn("second catch", self.game["messages"][-1]["content"])
        self.assertNotIn("Iven",self.game["messages"][-1]["content"])
        self.assertEqual(self.act("Go to the quay")["location"], "sluice")
        self.assertTrue(self.act("Turn the wheel")["flags"]["gate_raised"])
        self.assertEqual(self.act("Go to the quay")["location"], "quay")

    def test_solo_route_and_floor_ownership(self):
        self.escape_cell()
        self.assertEqual(self.act("Go to the quay")["location"],"corridor")
        self.act("I throw the rusted bar.")
        self.act("Go to the cell")
        self.act("I feel along the door.")
        self.assertNotIn("rusted_bar",self.act("Pick up the rusted bar")["inventory"])
        self.act("Go to the corridor")
        self.act("Go to the river gate")
        self.assertFalse(self.act("Turn the wheel")["flags"].get("gate_raised"))
        self.assertEqual(self.act("Go to the quay")["location"],"sluice")
        self.act("Go to the corridor")
        self.assertIn("rusted_bar",self.act("Pick up the rusted bar")["inventory"])
        self.act("Go to the river gate")
        self.assertTrue(self.act("Turn the wheel")["flags"]["gate_raised"])
        self.assertEqual(self.act("Go to the quay")["location"],"quay")

    def test_destination_context_and_failed_narration(self):
        self.escape_cell()
        with patch.object(engine,"mode",return_value="groq"), patch.object(
                engine,"call_model",side_effect=engine.ModelError("Offline")) as model:
            response=self.client.post(f"/api/games/{self.game['id']}/turn",
                json={"revision":self.game["revision"],"action":"Go to the watchroom"})
        self.assertEqual(response.status_code,502)
        world=json.loads(model.call_args.args[1][1]["content"].split("\n",1)[1])
        self.assertEqual(list(world["locations"]),["watchroom"])
        self.assertEqual([npc["id"] for npc in world["npcs"]],["person_1"])
        self.assertNotIn("hinge_pin",world["features"])
        self.assertEqual(main.read_game(self.game["id"])["state"]["location"],"corridor")
        self.assertIn("player",self.registry.get_location_contents("corridor"))
