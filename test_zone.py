import json
import os
import test_app
from unittest import TestCase
from unittest.mock import patch

import engine
import experience
import interpreter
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
                self.assertIn("warden renn",prompt)
                scene = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"].split("\n",1)[1])
                self.assertFalse(scene["npcs"][0]["acquainted"])
                self.assertNotIn("agency",scene["npcs"][0])
                self.assertNotIn("renn",self.client.get(f"/api/games/{self.game['id']}/debug-report").text.lower())
                self.assertNotIn("renn",json.dumps(self.game).lower())
                self.assertIn("warden",self.game["messages"][-1]["content"].lower())
            else:
                self.assertIn("Warden Renn",self.game["messages"][-1]["content"])
                self.assertIn("warden renn",prompt)
                self.assertTrue(self.registry.get_property("renn","acquainted"))
            self.assertNotIn("mara",prompt)

    def test_name_disclosure_through_ordinary_speech(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        reply = test_app.StorytellerTests.reply
        action = '"So what is your name, anyway?"'
        wrong = 'The rat replies, "They call me Whisker."'
        def exchange(disclosures, fail=False, retry=False):
            cmd = dict(type="social",actor="pipkin",response="speak",disclosures=disclosures)
            candidate = dict(label="Ask name",classification="explicit",evidence=action,
                             explanation="Talk to the rat",command=cmd)
            responses = [] if retry else [reply(self,{"actions":[candidate]})]
            responses.append(reply(self,status=429) if fail else reply(self,dict(narration=wrong,summary=wrong)))
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"),patch.object(
                    engine.httpx,"post",side_effect=responses) as post:
                if fail:
                    response = self.client.post(f"/api/games/{self.game['id']}/turn",
                        json=dict(revision=self.game["revision"],action=action))
                    self.assertEqual(response.status_code,502)
                else:
                    self.act(action)
            self.assertEqual(post.call_count, 1 if retry else 2)
            scene = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"].split("\n",1)[1])
            self.assertEqual(scene["npcs"][0]["name"],"Pipkin")
            self.assertFalse(scene["npcs"][0]["acquainted"])
        exchange([])
        self.assertNotIn("Whisker",self.game["messages"][-1]["content"])
        self.assertNotIn("pipkin",json.dumps(self.game).lower())
        exchange(["name"],fail=True)
        reg = test_registry.Registry(self.db,"cell",self.game["id"])
        self.assertFalse(reg.get_property("pipkin","acquainted"))
        self.assertNotIn("npc_state",main.read_game(self.game["id"])["state"])
        exchange(["name"], retry=True)
        saved = main.read_game(self.game["id"])
        self.assertTrue(saved["state"]["npc_state"]["pipkin"]["acquainted"])
        self.assertTrue(reg.get_property("pipkin","acquainted"))
        self.assertIn("Pipkin",saved["messages"][-1]["content"])
        self.assertNotIn("Whisker",saved["summary"])
        self.assertEqual(saved["last_changes"]["outcomes"][0]["command"]["response"],"speak")

    def test_devoted_cell_companion(self):
        self.assertNotIn("pipkin",self.registry.get_location_contents("cell"))
        self.game = self.client.post("/api/games?start=devoted").json()
        reg = test_registry.Registry(self.db,"cell",self.game["id"])
        self.assertIn("pipkin",reg.get_location_contents("cell"))
        self.assertNotIn("pipkin",json.dumps(self.game).lower())
        self.assertIn("rat",self.game["messages"][0]["content"])
        scene = reg.get_relevant_context(engine.WORLD,main.turn_context(self.game["id"])["state"],"")
        self.assertNotIn("alone",scene["opening"])
        self.assertNotIn("other occupant",scene["locations"]["cell"]["description"])
        self.act("Talk to the rat")
        self.assertIn("cheese",self.game["messages"][-1]["content"])
        self.assertNotIn("pipkin",json.dumps(self.game).lower())
        self.assertTrue(experience.recall(self.db,self.game["id"],"pipkin"))
        self.act("Ask the rat his name")
        self.assertIn("Pipkin",self.game["messages"][-1]["content"])
        self.assertEqual(self.act("Pray to Vesper and leave the cell")["location"],"corridor")
        self.assertNotIn("rat"," ".join(self.game["surroundings"]).lower().split())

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
        prayer,travel = self.game["last_changes"]["outcomes"]
        self.assertEqual(prayer["events"][-1]["result"],"swings open")
        self.assertEqual(travel["events"][0]["destination"],"corridor")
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

    def test_provider_intent_normalization(self):
        def review(label, text):
            raw = dict(label="Dance",classification=label,evidence=text,explanation="Exchange",
                       command=dict(type="social",actor="renn",response="express"),
                       reflection=dict(significance=2))
            parsed = interpreter.Interpretation.model_validate_json(json.dumps({"actions":[raw]}),
                         strict=True,context={"model_response":True})
            return interpreter.decide(parsed,text,engine.WORLD,{},"ai")

        dance = "I challenge the guard to a dance"
        for label in ("explicit"," Explicit Action ","explicit-action"):
            self.assertEqual(review(label,dance)["decision"],"execute")
        for label in ("past","negative","flavour","hypothetical"):
            self.assertEqual(review(label,dance)["commands"],[])
        for text in (dance,"I remember dancing","Maybe I will dance","I do not dance"):
            result = review("social",text)
            self.assertEqual(result["decision"],"confirm")
            self.assertEqual(result["encounter_notes"][0]["reflection"]["significance"],2)
        unknown = review("unrecognised",dance)
        self.assertEqual(unknown["decision"],"clarify")
        self.assertEqual(unknown["commands"],[])

    def test_relationship_guide_and_gift_assessment(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        reply = test_app.StorytellerTests.reply
        secret = "Might share supplies again."
        gift = reply(self,dict(narration="The rat hands you a ribbon.",summary="Ribbon received.",
                               new_items=[dict(name="ribbon",placement="player")]))
        response = reply(self,dict(narration="The rat accepts.",summary="Ribbon returned.",
                                   reflections={"1":dict(significance=1,trust=1,impression=secret),
                                                "2":dict(significance=5,respect=5)}))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[gift,response]) as post:
            self.act("/wait")
            self.act("Give the ribbon to the rat")
        prompts = [json.dumps(c.kwargs["json"]) for c in post.call_args_list]
        self.assertNotIn("review_actions",prompts[0])
        self.assertIn("good first impression",prompts[1])
        self.assertNotIn(secret,json.dumps(self.game))
        view = experience.recall(self.db,self.game["id"],"pipkin")
        self.assertEqual((view["trust"],view["respect"],view["impression"]),(1,0,secret))
        self.assertEqual(experience.Reflection(significance=2,trust=5,respect=-5).trust,2)
        self.assertEqual(experience.Reflection(significance=5,trust=-5).trust,-5)
        self.assertFalse(engine.NarratedTurn(narration="Hi",summary="Hi",
                                              reflections={"1":{"trust":100}}).reflections)

    def test_directed_views_are_bounded_and_recall_is_selective(self):
        key = self.game["id"]
        for turn in range(1,14):
            opinion = experience.Reflection(trust=-2,respect=2,fear=2,significance=5 if turn==1 else 1)
            experience.remember(self.db,key,"renn","mara",turn,f"event {turn}",opinion)
        view = experience.recall(self.db,key,"renn","mara")
        self.assertEqual([view[k] for k in ("trust","respect","fear","familiarity")],[-10,10,10,10])
        self.assertEqual({m["turn"] for m in view["memories"]},{1,12,13})
        self.assertIsNone(experience.recall(self.db,key,"mara","renn"))
        self.assertIsNone(experience.recall(self.db,key,"renn","player"))

    def test_private_recall_after_return_and_failed_narration(self):
        other = self.game["id"]
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act(self.game["shortcuts"][0]["action"])
        self.act("Go to the watchroom")
        reply = test_app.StorytellerTests.reply
        action = "I challenge the guard to dance"
        secret = "Suspects a diversion."
        candidate = dict(label="Challenge", evidence=action, classification="explicit",
                         explanation="A dance",command=dict(type="social",actor="renn"),
                         reflection=dict(significance=3,respect=1,trust=-1,impression=secret))
        def play(fail=False):
            with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx,"post",side_effect=[reply(self,{"actions":[candidate]}),
                    reply(self,status=503 if fail else 200)]) as post:
                if fail:
                    result = self.client.post(f"/api/games/{self.game['id']}/turn",
                        json={"revision":self.game["revision"],"action":action})
                    self.assertEqual(result.status_code,502)
                else:
                    self.act(action)
            self.assertEqual(post.call_count,2)
            self.assertNotIn(secret,json.dumps(post.call_args.kwargs["json"]))
            self.assertNotIn("review_actions",json.dumps(post.call_args.kwargs["json"]))
            self.assertIn("important quest help",json.dumps(post.call_args_list[0].kwargs["json"]))
            self.assertNotIn(secret,json.dumps(self.game))
            return json.dumps(post.call_args_list[0].kwargs["json"])
        self.assertNotIn(secret,play())
        self.act("Go to the corridor")
        self.act("Go to the watchroom")
        self.assertIn(secret,play())
        play(fail=True)
        key = self.game["id"]
        view = experience.recall(self.db,key,"renn")
        self.assertEqual((view["trust"],view["respect"],view["familiarity"]),(-2,2,2))
        self.assertEqual(len(view["memories"]),1)
        self.assertEqual(view["memories"][0]["occurrences"],2)
        self.assertIsNone(experience.recall(self.db,other,"renn"))
        self.assertIsNone(experience.recall(self.db,key,"mara"))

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

    def test_event_order_preserves_player_words_and_repeat(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        reply = test_app.StorytellerTests.reply
        action = "Hey Vesper, open the door!"
        for first in (True,False):
            candidate = dict(label="Appeal",evidence=action,classification="explicit",
                             explanation="Asks the patron for help.",command=dict(type="interact",target="prayer"))
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx,"post",side_effect=[reply(self,dict(actions=[candidate])),reply(self)]) as post:
                state = self.act(action)
            self.assertTrue(state["flags"]["unlocked:door_lock"])
            self.assertEqual(post.call_count,2)
            chat = post.call_args.kwargs["json"]["messages"]
            self.assertEqual(chat[-1],dict(role="user",content=action))
            payload = json.loads(chat[-2]["content"].split("\n",1)[1])
            self.assertFalse({"state_before","state_after","resolved_changes"} & payload.keys())
            event = payload["action_outcomes"][0]
            self.assertNotIn("message",event)
            self.assertNotIn("whisper the old vow",json.dumps(chat))
            if first:
                self.assertIn("shut iron door",chat[1]["content"])
                self.assertEqual([e["result"] for e in event["events"]],
                                 ["answers the appeal","slides back","swings open"])
                self.assertIn("god of locks",event["events"][0]["subject"])
                self.assertEqual(json.dumps(chat).count("swings open"),1)
                self.assertNotIn("unlocked:door_lock",json.dumps(payload))
            else:
                self.assertEqual([e["kind"] for e in event["events"]],["unchanged"])
                self.assertIn("open doorway",chat[1]["content"])

    def test_reinterpret_bad_or_unavailable_command(self):
        text = "i pray vesper, asking to open this cell door"
        reply = test_app.StorytellerTests.reply
        def response(command):
            return reply(self, {"actions":[dict(label="Prayer", evidence=text,
                classification="explicit", explanation="Request help",command=command)]})
        good = response(dict(type="interact",target="prayer"))
        for bad in [dict(type="social"),dict(type="social",actor="vesper"),
                    dict(type="interact",target="imaginary")]:
            self.game = self.client.post("/api/games?start=devoted").json()
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx,"post",side_effect=[response(bad),good,reply(self)]) as post:
                state = self.act(text)
            self.assertTrue(state["flags"]["unlocked:door_lock"])
            self.assertEqual(self.game["revision"],1)
            self.assertEqual(post.call_count,3)
            messages = post.call_args_list[1].kwargs["json"]["messages"]
            self.assertIn("Previous response failed",messages[-2]["content"])
            self.assertEqual(messages[-1]["content"],text)
            catalog = json.loads(messages[1]["content"].split("\n",1)[1])["catalog"]
            self.assertEqual([npc["id"] for npc in catalog["social"]],["pipkin"])
            self.assertIn("prayer",catalog["interact"])

    def test_retry_budget_and_quota_errors(self):
        reply = test_app.StorytellerTests.reply
        bad = reply(self,{"actions":[{"command":{"type":"social"}}]})
        for responses in ([bad,bad],[reply(self,status=429)]):
            self.game = self.client.post("/api/games?start=devoted").json()
            path = f"/api/games/{self.game['id']}"
            with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                    engine.httpx,"post",side_effect=responses) as post:
                result = self.client.post(path+"/turn",json={"action":"I appeal to Vesper","revision":0})
            self.assertEqual(result.status_code,502)
            self.assertEqual(post.call_count,len(responses))
            saved = self.client.get(path).json()
            self.assertEqual(saved["revision"],0)
            self.assertEqual(saved["state"],self.game["state"])

    def test_scene_survives_wait_and_does_not_repeat_acceptance(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act(self.game["shortcuts"][0]["action"])
        self.act("Go to the watchroom")
        reply = test_app.StorytellerTests.reply
        text = "I challenge the guard to a contest"
        candidate = dict(label="Contest",classification="explicit",evidence=text,
                         explanation="A challenge",command=dict(type="social",actor="renn"))
        note = "Player removed their shirt. The warden agreed to compete and goes next."
        responses = [reply(self,{"actions":[candidate]}),
            reply(self,dict(narration="Fine, says the warden.",summary="The warden responded with a grudging acceptance, inviting the duel.",
                            scene_note=note,replies=["I accept!"])),
            reply(self,dict(narration="He smiles.",summary="Nothing changed.")),
            reply(self,{"actions":[]}),
            reply(self,dict(narration="He poses.",summary="He joined in.",scene_note="The warden poses."))]
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=responses) as post:
            self.act(text)
            self.assertEqual(self.game["reactions"],[])
            self.act("/wait")
            self.act("He begins to flex.")
        calls = post.call_args_list
        self.assertEqual(len(calls),5)
        messages = calls[-1].kwargs["json"]["messages"]
        self.assertIn(note,messages[2]["content"])
        self.assertIn("He smiles.",messages[2]["content"])
        self.assertNotIn("I accept!",messages[2]["content"])
        self.assertEqual(messages[-1]["content"],"He begins to flex.")
        self.assertEqual(self.game["last_changes"]["outcomes"][0]["scene_note"],"The warden poses.")

    def test_reaction_buttons_are_saved_and_bound_to_one_turn(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act(self.game["shortcuts"][0]["action"])
        self.act("Go to the watchroom")
        reply = test_app.StorytellerTests.reply
        text = "I challenge the guard to a flexing contest"
        candidate = dict(label="Contest",classification="explicit",evidence=text,
                         explanation="A challenge",command=dict(type="social",actor="renn"))
        lines = ["Those are your muscles?", "Give me a moment."]
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[reply(self,{"actions":[candidate]}),
                reply(self,dict(narration="He looks up.",summary="Challenge.",replies=lines))]) as post:
            before = self.act(text)
        self.assertEqual(post.call_count,2)
        options = self.game["reactions"]
        self.assertEqual(len(options),3)
        self.assertEqual(options[0],"The warden accepts the challenge.")
        self.assertIn(lines[0],options[1])
        self.assertIn(lines[1],options[2])
        url = f"/api/games/{self.game['id']}"
        self.assertEqual(self.client.get(url).json()["reactions"],options)
        revision = self.game["revision"]
        self.assertEqual(self.act("/reaction 2"),before)
        self.assertIn(lines[0],self.game["messages"][-1]["content"])
        self.assertFalse(self.game["reactions"])
        self.assertEqual(self.client.post(url+"/turn",json={"action":"/reaction 1","revision":revision}).status_code,409)

    def test_directed_roleplay(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act(self.game["shortcuts"][0]["action"])
        self.act("Go to the watchroom")
        before = self.game["state"]
        reply = test_app.StorytellerTests.reply
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[reply(self)]) as post:
            self.assertEqual(self.act("/force warden to accept"),before)
        self.assertEqual(post.call_count,1)
        prompt = json.dumps(post.call_args.kwargs["json"]["messages"])
        self.assertNotIn("/force",prompt)
        self.assertIn("Warden Renn",prompt)
        self.assertNotIn("renn",json.dumps(self.game).lower())
        self.assertIn("The warden accepts the challenge.",self.game["messages"][-1]["content"])
        self.assertIn("accepts the challenge",self.game["summary"])
        self.assertEqual(self.act("/force the guard to decline the flexing contest"),before)
        self.assertIn("declines the flexing contest",self.game["messages"][-1]["content"])
        for text in ("/force warden to give me the key","/force prisoner to accept",
                     "/force warden to accept; /pickup brass_key"):
            result = self.client.post(f"/api/games/{self.game['id']}/turn",
                json={"action":text,"revision":self.game["revision"]}).json()
            self.assertEqual(result["pending_action"]["status"],"needs_clarification")
            self.assertEqual(result["state"],before)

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
        view = experience.recall(self.db,self.game["id"],"renn")
        self.assertEqual(view["familiarity"],1)
        self.assertEqual(len(view["memories"]),2)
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
        # The rescue uses the existing narration call, with no scripted opinion gain.
        reply = test_app.StorytellerTests.reply(self,dict(narration="The lock opens.",summary="The prisoner is free.",
                    reflections={"1":dict(significance=4,trust=3,respect=2),"2":dict(trust=1)}))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"),patch.object(
                engine.httpx,"post",side_effect=[reply]) as post:
            self.act("Free Mara")
        self.assertEqual(post.call_count,1)
        self.assertIn("review_actions",json.dumps(post.call_args.kwargs["json"]))
        view = experience.recall(self.db,self.game["id"],"mara")
        self.assertEqual((view["trust"],view["respect"]),(3,2))
        self.act("Free Mara")
        self.assertEqual(experience.recall(self.db,self.game["id"],"mara"),view)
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
