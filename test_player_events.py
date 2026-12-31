"""Journal integration checks with an isolated SQLite file and no provider traffic."""
import json
import os
from unittest import TestCase
from unittest.mock import patch

import engine
import experience
import main
import player_events
import test_app
import test_registry


class JournalTests(TestCase):
    setUp = test_registry.RegistryTests.setUp

    @property
    def url(self):
        return "/api/games/" + self.game["id"]

    def act(self, text, request_id=None):
        result = self.client.post(self.url + "/turn?recent=true", json={
            "action": text, "revision": self.game["revision"], "request_id": request_id})
        self.assertEqual(result.status_code, 200, result.text[:200])
        self.game = result.json()
        return self.game["journal"]

    def test_discovery_detachment_pickup_and_throw(self):
        first = self.act("Feel along the door")
        self.assertNotIn("brick", json.dumps(first).lower())
        self.assertIn("Rusted iron bar", json.dumps(first))
        self.assertEqual(self.act("Feel along the door"), first)
        pulled = self.act("I brace my foot against the door and pull the rusted bar.")
        self.assertIn("came loose", json.dumps(pulled["turns"][0]))
        taken = self.act("Pick up the rusted bar")["turns"][0]["entries"]
        self.assertEqual(taken, [{"kind":"gain", "text":"Rusted iron bar added to inventory."}])
        thrown = self.act("I throw the rusted bar.")["turns"][0]["entries"]
        self.assertEqual(thrown, [{"kind":"loss", "text":"Rusted iron bar removed from inventory."}])

    def test_no_private_attitude_or_unintroduced_name(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.assertFalse(self.game["journal"]["turns"])
        secret = "Secretly plans an ambush"
        action = "I offer the rat my friendship."
        reply = test_app.StorytellerTests.reply
        def exchange(reflection):
            candidate = dict(label="Friendship", evidence=action, classification="explicit",
                             explanation="An offer", command=dict(type="social", actor="pipkin"),
                             reflection=dict(reflection, impression=secret))
            with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                    engine.httpx, "post", side_effect=[reply(self,dict(actions=[candidate])),
                    reply(self,dict(narration="The rat nods.", summary="A nod."))]) as post:
                journal = self.act(action)
                self.assertEqual(post.call_count, 2)
                return journal
        hidden = exchange(dict(trust=1, respect=1))
        self.assertFalse(hidden["turns"])
        public = exchange(dict(respect=1, fear=1, shown="respect"))
        self.assertEqual(public["turns"], [{"turn":2, "entries":[
            {"kind":"person", "text":"The rat seems to have gained respect for you."}]}])
        self.assertNotIn(secret, json.dumps(self.game))
        self.assertNotIn("pipkin", json.dumps(public).lower())
        self.assertEqual(exchange(dict(shown="trust", fear=-1)), public)
        met = self.act("Ask the rat his name")
        self.assertIn("Pipkin", json.dumps(met["turns"][0]))
        self.assertEqual(met["turns"][1], public["turns"][0])
        self.assertEqual(self.act("Ask the rat his name"), met)

    def test_reaction_respects_caps_repeats_and_memory_significance(self):
        def commit(turn, event="gift", **fields):
            return experience.remember(self.db, self.game["id"], "observer", "player", turn,
                                       event, experience.Reflection(**fields))
        self.assertIsNone(commit(1, fear=-1, shown="fear"))
        self.assertEqual(commit(2, fear=1, shown="fear"), "fear_up")
        self.assertIsNone(commit(2, fear=-1, shown="fear"))
        self.assertEqual(commit(3, fear=-1, shown="fear"), "fear_down")
        self.assertIsNone(commit(4, trust=5, significance=5, shown="bad value"))
        self.assertEqual(commit(5, trust=5, significance=5, shown="trust"), "trust_up")
        self.assertIsNone(commit(6, trust=1, shown="trust"))
        self.assertIsNone(commit(7, "wave", significance=1, shown="memory"))
        self.assertEqual(commit(8, "rescue", significance=4, shown="memory"), "memory")
        self.assertIsNone(commit(9, "rescue", significance=4, shown="memory"))

    def test_history_pagination_and_idempotence(self):
        for i in range(7):
            self.act("Stub my toe", str(i))
        journal = self.game["journal"]
        self.assertTrue(journal["more"])
        self.assertEqual([g["turn"] for g in journal["turns"]], [7,6,5,4,3])
        self.assertEqual(journal["turns"][0]["entries"][0]["text"], "You stubbed your toe, taking 1 damage.")
        replay = self.client.post(self.url + "/turn", json={
            "action":"Stub my toe", "revision":6, "request_id":"6"}).json()
        self.assertEqual(replay["journal"], journal)
        for _ in range(13):
            self.assertEqual(self.act("Wait"), journal)
        older = self.client.get(self.url + "/events?before=3").json()
        self.assertEqual([g["turn"] for g in older["turns"]], [2,1])
        self.assertFalse(older["more"])
        self.assertEqual(self.client.get(self.url + "/events?before=0").status_code, 422)
        other = self.client.post("/api/games").json()
        self.assertFalse(self.client.get("/api/games/" + other["id"] + "/events?before=9").json()["turns"])
        self.assertEqual(self.client.get("/api/games/missing/events?before=1").status_code, 404)

    def test_failed_narration_never_publishes_preview(self):
        reply = test_app.StorytellerTests.reply(self, status=503)
        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="fixture"), patch.object(
                engine.httpx, "post", return_value=reply):
            result = self.client.post(self.url + "/turn", json={"revision":0, "action":"Stub my toe"})
        self.assertEqual(result.status_code, 502)
        saved = self.client.get(self.url).json()
        self.assertEqual(saved["revision"], 0)
        self.assertEqual(saved["journal"], {"turns":[], "more":False})

    def test_legacy_history_rebuild_is_safe_to_repeat(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act("Pray to Vesper")
        first = self.game["journal"]
        self.assertIn("cell door", json.dumps(first))
        self.assertNotIn("unlocked:", json.dumps(first))
        self.assertEqual(self.act("Pray to Vesper"), first)
        self.act("Go to the corridor")
        self.act("Ask the prisoner her name")
        expected = self.game["journal"]
        with self.db:
            self.db.execute("DROP TABLE player_events")
            player_events.install(self.db, main.WORLDS)
            player_events.install(self.db, main.WORLDS)
        self.assertEqual(self.client.get(self.url).json()["journal"], expected)

    def test_preview_inspection_and_cancel_add_nothing(self):
        with patch.object(main, "WORLD", engine.INN):
            self.game = self.client.post("/api/games").json()
        self.assertFalse(self.act("I could do with a beer")["turns"])
        url = self.url + "/pending/" + self.game["pending_action"]["id"]
        self.game = self.client.post(url, json={"decision":"cancel"}).json()
        self.assertFalse(self.act("OOC: What is my health?")["turns"])
        self.assertFalse(self.act("I could do with a beer")["turns"])
        url = self.url + "/pending/" + self.game["pending_action"]["id"]
        saved = self.client.post(url, json={"decision":"confirm"}).json()
        self.assertEqual(saved["journal"]["turns"][0]["entries"], [{"kind":"loss","text":"You spent 1 silver on a beer."}])

    def test_wall_damage_uses_actual_loss_and_improves_legacy_entries_on_read(self):
        for turn, action, amount in [(1, "i punch the wall as hard as i can", 3),
                                     (2, "I punch the wall", 1)]:
            entries = self.act(action)["turns"][0]["entries"]
            self.assertEqual(entries, [{"kind":"loss", "text":f"You hurt yourself punching the wall, taking {amount} damage."}])
            with self.db:
                self.db.execute("UPDATE player_events SET entries=? WHERE game_id=? AND revision=?",
                                (json.dumps([dict(kind="loss", text=f"-{amount} HP")]), self.game["id"], turn))
        reloaded = self.client.get(self.url).json()
        self.assertEqual(reloaded["journal"], self.game["journal"])
        self.assertEqual(reloaded["state"]["health"], 96)
        self.assertEqual(reloaded["revision"], 2)

    def test_one_turn_can_injure_and_heal_even_with_no_net_loss(self):
        with patch.object(main, "WORLD", engine.INN):
            self.game = self.client.post("/api/games").json()
        entries = self.act("/injury stub_toe; /rest")["turns"][0]["entries"]
        self.assertEqual([e["kind"] for e in entries], ["loss", "gain"])
        self.assertIn("1 damage", entries[0]["text"])
        self.assertIn("recovered 1 HP", entries[1]["text"])
