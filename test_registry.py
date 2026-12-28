import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import engine
import main
from memory import Memory, local_state
from registry import Registry, import_world


class RegistryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, STORYTELLER_DB=str(Path(temp.name)/"test.db"),
                         STORYTELLER_MODE="demo")
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(main.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.db = main.database()
        self.addCleanup(self.db.close)
        self.game = self.client.post("/api/games").json()
        self.registry = Registry(self.db, "cell", self.game["id"])

    def test_overlay_and_attachment_isolation(self):
        other = self.client.post("/api/games").json()
        untouched = Registry(self.db, "cell", other["id"])
        self.assertIn(("attached_to","wall"), self.registry.get_relationships("loose_brick"))
        result = self.client.post(f"/api/games/{self.game['id']}/turn",json={
            "action":"I pull out the loose brick and pick it up.", "revision":0})
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.registry.get_property("loose_brick","owner"),"player")
        self.assertEqual(self.registry.incoming("player","owned_by"), {"loose_brick"})
        self.assertNotIn(("attached_to","wall"), self.registry.get_relationships("loose_brick"))
        self.assertNotIn("loose_brick", self.registry.incoming("wall","attached_to"))
        self.assertIn("loose_brick", untouched.incoming("wall","attached_to"))
        self.assertIn(("attached_to","wall"), untouched.get_relationships("loose_brick"))
        self.assertFalse(untouched.incoming("player","owned_by"))
        self.assertEqual(untouched.get_property("loose_brick","material"),"brick")
        self.assertEqual(self.registry.incoming("door","attached_to"),
                         {"rusted_bar","middle_bar","right_bar","door_lock","hinge_pin"})

    def test_lock_and_hinge_are_separate_discoveries(self):
        def act(text, revision):
            response = self.client.post(f"/api/games/{self.game['id']}/turn",
                                        json={"revision":revision,"action":text})
            self.assertEqual(response.status_code,200)
            return response.json()
        self.assertEqual(act("I feel along the lock plate.",0)["last_changes"]["outcomes"][0]["discoveries"],["door_lock"])
        self.assertIs(self.registry.get_property("door_lock","locked"),True)
        self.assertEqual(act("I examine the lower hinge.",1)["last_changes"]["outcomes"][0]["discoveries"],["hinge_pin"])
        game = act("I pull the hinge pin and pick it up.",2)
        self.assertEqual(game["state"]["inventory"],["hinge_pin"])
        self.assertNotIn("hinge_pin",self.registry.incoming("door","attached_to"))
        self.assertIn("door_lock",self.registry.incoming("door","attached_to"))
        self.assertEqual(self.registry.get_property("hinge_pin","owner"),"player")
        hit = act("I strike the lock.",3)["last_changes"]["outcomes"][0]
        self.assertEqual(hit["assessment"]["resistance"],6)

    def test_transfer_and_promotion(self):
        with patch.object(main,"WORLD",engine.INN):
            game = self.client.post("/api/games").json()
        reg = Registry(self.db,"inn",game["id"])
        result = self.client.post(f"/api/games/{game['id']}/turn",
                                  json={"revision":0,"action":"/give longsword senna"})
        self.assertEqual(result.status_code,200)
        self.assertIn("longsword",reg.incoming("senna","owned_by"))
        self.assertNotIn("longsword",reg.incoming("player","owned_by"))
        self.assertEqual(reg.get_property("longsword","material"),"steel")
        old = result.json()["state"]
        new = copy.deepcopy(old)
        new["objects"]["stool"] = dict(name="Stool",material="wood",condition="intact",
                                       location="inn",source="recent narration",properties={"colour":"red"})
        new["item_owners"]["stool"]="floor"
        with self.db:
            reg.sync(new,old)
            self.assertEqual(reg.get_property("stool","colour"),"red")
            self.assertIn("stool",reg.get_location_contents("inn"))
            reg.sync(old,new)
        self.assertIsNone(reg.get_entity("stool"))

    def test_local_retrieval_and_visibility(self):
        world = copy.deepcopy(engine.WORLD)
        world["locations"]["elsewhere"] = dict(name="Elsewhere")
        world["npcs"] = [
            dict(id="visitor",name="Visitor",location="cell",goal="Trade",author_only_secret="private"),
            dict(id="remote",name="Remote",location="elsewhere",goal="Sleep")]
        with self.db:
            import_world(self.db,"cell",world)
        state = self.game["state"]
        state["objects"]["distant"] = dict(location="elsewhere")
        state["item_owners"]["distant"] = "remote"
        scene = self.registry.get_relevant_context(world,state,"Talk to visitor")
        self.assertEqual(scene["npcs"],[dict(id="visitor",name="Visitor",location="cell",goal="Trade")])
        self.assertNotIn("elsewhere",scene["locations"])
        self.assertNotIn("distant",json.dumps(local_state(state,scene)))
        self.assertNotIn("loose_brick", Memory(scene,state,set(),[]).facts)
        idle = self.registry.get_relevant_context(world,state,"wait")
        self.assertNotIn("goal", idle["npcs"][0])

    def test_failed_projection_rolls_back_entire_turn(self):
        with self.db:
            self.db.execute("""CREATE TRIGGER reject_owner BEFORE INSERT ON game_relationships
                WHEN NEW.relation='owned_by' BEGIN SELECT RAISE(ABORT,'test failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.client.post(f"/api/games/{self.game['id']}/turn",json={
                "action":"I pull out the loose brick and pick it up.", "revision":0})
        saved = main.read_game(self.game["id"])
        for field in ("state","revision","messages","change_log"):
            self.assertEqual(saved[field],self.game[field])
        self.assertIsNone(self.registry.get_property("loose_brick","detached"))

    def test_legacy_fixture_migration_and_equip(self):
        state = self.game["state"]
        state["flags"]["rusted_bar_detached"] = True
        with self.db:
            self.db.execute("UPDATE games SET state=? WHERE id=?", (json.dumps(state), self.game["id"]))
        with TestClient(main.app) as client:
            game = main.read_game(self.game["id"])
            self.assertEqual(game["revision"], 0)
            self.assertEqual(game["state"]["floor_locations"], {"rusted_bar":"cell"})
            self.assertNotIn("rusted_bar", self.registry.incoming("door", "attached_to"))
            self.assertTrue(self.registry.get_property("rusted_bar","discretionary"))
            response = client.post(f"/api/games/{self.game['id']}/turn",
                                   json={"revision":0, "action":"equip the iron bar"})
            self.assertEqual(response.json()["state"]["inventory"], ["rusted_bar"])
            self.assertIn("rusted_bar", self.registry.incoming("player", "owned_by"))

    def test_repeated_startup_backfills_without_rewriting_history(self):
        with self.db:
            self.db.execute("DELETE FROM game_entities")
        for _ in range(2):
            with TestClient(main.app):
                self.assertEqual(self.registry.get_property("player","health"),100)
                self.assertEqual(main.read_game(self.game["id"]),self.game)
                self.assertEqual(self.db.execute("SELECT count(*) FROM game_entities").fetchone()[0],1)
