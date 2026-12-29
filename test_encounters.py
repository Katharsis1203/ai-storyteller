"""An unrelated ferry crossing exercises the same mechanics without engine branches."""
import unittest
import rules
import zone


class FerryTests(unittest.TestCase):
    def setUp(self):
        self.actor=dict(id="pilot",name="Iris",location="landing",agency={
            "hostility":"angry","capability":"tension","agreement":"helping",
            "equipment":{"oar":{"name":"ash oar","impact":"trivial"}}})
        self.world=dict(
            locations={"landing":{"exits":["islet"]},"islet":{"exits":[]}},
            items={"grapple":"Grappling hook"},item_uses={"grapple":["tension"]},
            npcs=[self.actor],features={},
            _zone={"rooms":{"landing":{
                "barriers":{"islet":{"flag":"moored","blocked":"The ferry drifts."}},
                "mechanisms":{"moor":{"flag":"moored","capability":"tension",
                    "name":"Secure ferry","blocked":"Line slack.","success":"Line secured."}}}}})
        self.state = rules.GameState(location="landing",silver=0,health=10,max_health=10,
                                     inventory=[],flags={},item_owners={}).model_dump()

    def resolve(self,*commands):
        return rules.resolve_commands(self.state,list(commands),self.world)

    def test_improvisation_does_not_commit_help_or_transfer_possessions(self):
        offer = dict(type="social",actor="pilot",intent="Accept a storytelling contest",
                     discretionary="Iris laughs and gestures for the first tale.")
        outcome = self.resolve(offer)
        self.assertTrue(outcome.outcomes[0]["success"])
        self.assertEqual(outcome.state,self.state)
        for invalid in [dict(offer,actor="absent"),dict(offer,tool="oar"),
                        dict(offer,response="assist"),dict(offer,response="assist",subject="other")]:
            result = self.resolve(invalid)
            self.assertEqual(result.outcomes[0]["status"],"blocked")
            self.assertEqual(result.state,self.state)
        self.state["actor_health"]={"pilot":0}
        self.assertFalse(self.resolve(offer).events)

    def test_expressive_attitude_is_independent_of_player_goal(self):
        challenge = dict(type="social",actor="pilot",response="express",player_intent="Provoke a fight")
        self.state["flags"]["helping"] = True
        self.assertEqual(self.resolve(challenge).state, self.state)
        angry = self.resolve(dict(challenge, attitude="hostile"))
        self.assertEqual(angry.state["flags"], {"angry":True,"helping":False})
        self.assertEqual(angry.state["health"],10)
        self.state = angry.state
        calm = self.resolve(dict(challenge, attitude="calm"))
        self.assertEqual(calm.state["flags"], {"angry":False,"helping":False})

    def test_social_decision_and_optional_effect(self):
        offer = dict(type="social",actor="pilot",decision="accepted",subject="tension")
        self.assertEqual(self.resolve(offer).state,self.state)
        self.assertTrue(self.resolve(offer).outcomes[0]["success"])
        gift = dict(type="give",item="spool",discovery=dict(name="spool",material="wood"))
        offer.update(subject="spool",request=gift)
        result = self.resolve(offer)
        self.assertEqual(result.state["inventory"],["spool"],result.outcomes)
        self.assertEqual(result.outcomes[0]["fulfillment"],"completed")
        self.assertEqual(result.chains[0]["children"][0]["request"]["type"],"give")
        self.assertEqual(self.resolve(offer,dict(type="pickup",target="moon")).state,self.state)
        for choice in ("refused","counteroffer"):
            self.assertEqual(self.resolve(dict(offer,decision=choice)).state,self.state)
        refused = self.resolve(dict(offer,response="assist",decision="refused",subject="tension"))
        self.assertEqual(refused.state,self.state)
        self.assertEqual(refused.outcomes[0]["command"]["decision"],"refused")
        self.assertFalse(refused.chains[0]["children"])
        for key in ("grapple","oar","gold"):
            failed = self.resolve(dict(offer,request=dict(type="give",item=key,discovery=dict(name=key))))
            self.assertEqual(failed.state,self.state)
            self.assertEqual(failed.outcomes[0]["fulfillment"],"unavailable")
        self.world["_props"] = {"spool":dict(name="spool",material="iron",size="small",condition="worn")}
        self.assertEqual(self.resolve(offer).state["objects"]["spool"]["material"],"iron")
        self.state = self.resolve(offer).state
        self.assertEqual(self.resolve(offer).outcomes[0]["fulfillment"],"unavailable")
        self.state = self.resolve(dict(type="give",item="spool",target="pilot")).state
        self.assertEqual(self.resolve(offer).state["inventory"],["spool"])
        self.actor["agency"]["within_reach"] = False
        failed = self.resolve(offer)
        self.assertEqual(failed.outcomes[0]["fulfillment"],"unavailable")
        self.assertEqual(failed.state,self.state)

    def test_actor_contact_limits_and_rollback(self):
        self.state.update(inventory=["grapple"],item_owners={"grapple":"player"})
        hit = dict(type="apply_force",target="Iris",method="strike",tool="grapple")
        miss = self.resolve(hit, dict(type="pickup",target="missing"))
        self.assertEqual(miss.state,self.state)
        self.assertFalse(miss.events)
        self.actor["agency"]["within_reach"]=False
        self.assertEqual(self.resolve(hit).state,self.state)
        self.actor["agency"]["within_reach"]=True
        self.assertEqual(self.resolve(dict(hit,tool="imaginary")).state,self.state)
        self.actor["location"]="islet"
        self.assertEqual(self.resolve(hit).state,self.state)
        self.actor["location"]="landing"
        self.state["actor_health"]={"pilot":3}
        self.assertEqual(self.resolve(dict(type="social",actor="pilot",response="strike",
                            reason="Threat",tool="oar",attitude="hostile")).state,self.state)
        result=self.resolve(hit)
        self.assertEqual(result.state["actor_health"],{"pilot":0})
        self.assertEqual(result.outcomes[0]["assessment"]["condition"],"dead")
        self.assertFalse(zone.profile(self.actor,result.state)["able"])
        self.state=result.state
        self.assertEqual(self.resolve(hit).outcomes[0]["status"],"blocked")

    def test_local_alias_ambiguity_and_privacy(self):
        from memory import local_state
        self.actor["agency"]["names"]=["sailor"]
        self.world["npcs"].append(dict(id="other",name="Kip",location="landing",
                                         agency=dict(hostility="other_angry", names=["sailor"])))
        attack=dict(type="apply_force",method="strike",target="sailor")
        self.assertEqual(self.resolve(attack).outcomes[0]["status"],"blocked")
        self.world["npcs"][-1]["location"]="islet"
        self.state["actor_health"]={"other":4}
        result=self.resolve(attack)
        self.assertEqual(result.state["actor_health"], {"other":4,"pilot":11})
        self.assertEqual(local_state(result.state,self.world)["actor_health"], {"pilot":11})

    def test_alternative_tool_or_consent_and_rollback(self):
        moor=dict(type="interact",target="moor")
        cross=dict(type="move",target="islet")
        aid=dict(type="social",actor="pilot",response="assist",subject="tension",reason="Shared destination.")
        self.assertEqual(self.resolve(moor,cross).state,self.state)
        self.assertEqual(self.resolve(aid,dict(moor,tool="missing")).state,self.state)
        self.assertEqual(self.resolve(aid,moor,cross).state["location"],"islet")
        self.state.update(inventory=["grapple"],item_owners={"grapple":"player"})
        self.assertEqual(self.resolve(dict(moor,tool="grapple"),cross).state["location"],"islet")

    def test_permission_is_scoped_and_distant_flags_stay_private(self):
        self.actor["agency"].update(permission="ticket_grant",controls="ticket")
        self.world["features"]={key:dict(guard="pilot",portable=True,location="landing")
                                for key in ("ticket","purse")}
        self.world["items"].update(ticket="Ticket",purse="Purse")
        self.state["flags"].update(ticket_grant=True,angry=False,remote_secret=True)
        self.assertEqual(zone.local_flags(self.state,self.world),dict(ticket_grant=True,angry=False))
        self.assertEqual(self.resolve(dict(type="pickup",target="purse")).state,self.state)
        self.assertEqual(self.resolve(dict(type="pickup",target="ticket")).state["inventory"],["ticket"])

    def test_hostility_does_not_grant_weapon_or_access(self):
        hit=dict(type="social",actor="pilot",response="strike",tool="oar",
                 attitude="hostile",reason="Immediate threat.")
        self.assertEqual(self.resolve(hit).state["health"],9)
        for invalid in (dict(hit,actor="absent"),dict(hit,tool="invented"),
                        dict(hit,attitude="calm"),dict(hit,response="permit",tool=None)):
            self.assertEqual(self.resolve(invalid).state,self.state)
        self.actor["agency"]["within_reach"]=False
        self.assertEqual(self.resolve(hit).state,self.state)
        self.actor["agency"]["within_reach"]=True
        self.state["item_owners"]["oar"]="floor"
        self.assertEqual(self.resolve(hit).state,self.state)
