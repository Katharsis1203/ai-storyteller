import json
import os
import unittest
from unittest.mock import patch

import engine
import situation
import test_app
import test_registry
import test_zone


class SituationTests(unittest.TestCase):
    setUp = test_registry.RegistryTests.setUp
    act = test_zone.SevenLocksTests.act

    def room(self):
        self.game = self.client.post("/api/games?start=devoted").json()
        self.act(self.game["shortcuts"][0]["action"])
        self.act("Go to the watchroom")

    def turn(self, updates, action="/wait", interpret=False):
        reply = test_app.StorytellerTests.reply
        responses = [reply(self, {"actions":[]})] if interpret else []
        responses.append(reply(self, dict(narration="A moment passes.",summary="Still here.",
                                          situation_updates=updates)))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=responses) as post:
            self.act(action)
        self.assertEqual(post.call_count,len(responses))
        return [call.kwargs["json"]["messages"] for call in post.call_args_list]

    def recall(self):
        return situation.recall(self.db,self.game["id"],{"player","renn","watchroom"})

    def test_local_continuity_and_atomic_edits(self):
        other = self.game["id"]
        self.room()
        initial = self.game["state"]
        detail = "The warden goes next in the contest."
        add = dict(operation="add",entities=["player","person_1"],detail=detail)
        self.turn([add,add,dict(operation="add",entities=["player"],detail="Sleeves rolled up."),
                   dict(operation="add",entities=["player"],detail="Wrong",health=999)])
        self.assertEqual(self.game["state"],initial)
        self.assertFalse(situation.recall(self.db,other,{"player","renn"}))
        entries = self.recall()
        self.assertEqual(len(entries),2)
        shared = next(e for e in entries if "renn" in e["entities"])
        personal = next(e for e in entries if e!=shared)
        self.assertEqual(situation.recall(self.db,self.game["id"],{"player"}),[personal])
        for _ in range(7):
            self.act("Wait")
        prompts = self.turn([dict(operation="update",id=shared["id"],detail="Player goes next."),
                             dict(operation="remove",id=personal["id"])],"He flexes.",True)
        for messages in prompts:
            self.assertIn(detail,json.dumps(messages))
        self.assertIn("Warden Renn",json.dumps(prompts[-1]))
        self.assertNotIn("renn",json.dumps(self.game).lower())
        self.assertEqual([e["detail"] for e in self.recall()],["Player goes next."])
        self.act("Go to the corridor")
        self.assertNotIn("Player goes next.",json.dumps(self.turn([dict(operation="remove",id=shared["id"])])))
        self.assertEqual(self.recall()[0]["id"],shared["id"])

    def test_failed_turn_and_profile_conflicts(self):
        self.turn([dict(operation="add",entities=["player"],detail="Waiting in silence."),
                   dict(operation="add",entities=["cell"],detail="The wooden wall is wet.")])
        self.assertEqual(self.db.execute("SELECT count(*) FROM situations").fetchone()[0],1)
        entry = self.recall()[0]
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",return_value=test_app.StorytellerTests.reply(self,status=503)):
            response = self.client.post(f"/api/games/{self.game['id']}/turn",
                json=dict(revision=self.game["revision"],action="/wait"))
            self.assertEqual(response.status_code,502)
        self.assertEqual(self.recall(),[entry])

    def test_invalid_optional_updates_and_limits(self):
        self.assertEqual(situation.proposals([None,{},dict(operation="remove",id=True),
                                              dict(operation="add",entities=["player"],detail="x"*161)]),[])
        self.turn([dict(operation="add",entities=["loose_brick"],detail="Hidden"),
                   dict(operation="add",entities=["person_1"],detail="Absent")])
        self.assertFalse(self.db.execute("SELECT 1 FROM situations").fetchone())
        for index in range(3):
            self.turn([dict(operation="add",entities=["player"],detail=f"Pose {index}-{n}")
                       for n in range(6)])
        self.assertEqual(len(self.recall()),situation.CONTEXT_LIMIT)
        self.assertEqual(self.db.execute("SELECT count(*) FROM situations").fetchone()[0],12)
