"""Offline rule, transaction and narration-boundary tests. No real model calls."""
import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
import engine
import main
import rules
from chains import RequestChain


class StorytellerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"STORYTELLER_MODE": "demo", "STORYTELLER_DB": str(Path(self.temp.name)/'test.sqlite3')})
        self.env.start()
        self.client = TestClient(main.app)
        self.client.__enter__()
        with patch.object(main, 'WORLD', engine.INN):
            self.game = self.client.post('/api/games').json()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.env.stop()
        self.temp.cleanup()

    def current(self):
        return self.client.get(f"/api/games/{self.game['id']}").json()

    def turn(self, action, revision=None, request_id=None, intent='story'):
        if revision is None: revision = self.current()['revision']
        return self.client.post(f"/api/games/{self.game['id']}/turn", json={"action":action,"revision":revision,"request_id":request_id,"intent":intent})

    def assert_gameplay_unchanged(self, expected):
        actual=self.current()
        for field in ('id','revision','state','summary','messages','last_changes','change_log'):
            self.assertEqual(actual[field],expected[field],field)

    def report(self):
        return self.client.get(f"/api/games/{self.game['id']}/debug-report").json()

    def resolve(self, action, state=None):
        return rules.resolve_action(state or self.game['state'], action, engine.INN)

    def reply(self, content=None, status=200):
        return httpx.Response(status, request=httpx.Request('POST','https://api.groq.com/openai/v1/chat/completions'), json={"id":"fixture","usage":{"total_tokens":42},"choices":[{"finish_reason":"stop","message":{"content":json.dumps(content or {"narration":"Fixture narration.","summary":"Fixture memory."})}}]})

    def test_reader_assets_are_served_for_game_and_playtest(self):
        for page in ("/", "/playtest"):
            self.assertIn("/assets/passages.js", self.client.get(page).text)
        for name in ("game.js", "reader.css", "night.svg", "passages.js", "passages.css",
                     "journal.js", "journal.css"):
            with self.subTest(name=name):
                response = self.client.get("/assets/" + name)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.content)
        self.assertEqual(self.client.get("/assets/world.json").status_code, 404)

    def test_playtest_retries_only_throttled_stage(self):
        self.assertIn("Prompt queue",self.client.get("/playtest").text)
        self.assertIn('/playtest',self.client.get("/").text)
        text = "I buy one meal at the counter."
        action = dict(label="Buy meal",evidence=text,classification="explicit",explanation="Order food",
                      command=dict(type="buy",product="meal",quantity=1))
        cooldown = self.reply(status=429)
        cooldown.headers["retry-after"]="3"
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",side_effect=[self.reply(dict(actions=[action])),cooldown,self.reply()]) as post, patch.object(
                engine.time,"sleep") as sleep:
            url = "/api/games/"+self.game["id"]+"/turn"
            request = dict(action=text,revision=0,playtest=True,request_id="playtest-duplicate")
            response = self.client.post(url,json=request)
            self.assertEqual(response.status_code,200,response.text[:150])
            self.assertEqual(response.json()["revision"],1)
            self.assertEqual(self.client.post(url,json=request).json()["revision"],1)
            self.assertEqual(post.call_count,3)
            self.assertEqual(post.call_args_list[1].kwargs["json"],post.call_args_list[2].kwargs["json"])
            sleep.assert_called_once_with(4)

    def test_playtest_limits(self):
        self.assertEqual(engine.playtest_delay(httpx.Response(429,text="Please try again in 1.4025s.")),2.4025)
        self.assertIsNone(engine.playtest_delay(httpx.Response(429,text="tokens per day",headers={"retry-after":"3"})))
        self.assertIsNone(engine.playtest_delay(httpx.Response(429,headers={"retry-after":"999"})))
        with patch.dict(os.environ,STORYTELLER_MODE="groq",GROQ_API_KEY="test-only"), patch.object(
                engine.httpx,"post",return_value=httpx.Response(429,text="tokens per minute",
                request=httpx.Request("POST","https://example.invalid"))) as post, patch.object(engine.time,"sleep"):
            response = self.client.post("/api/games/"+self.game["id"]+"/turn",
                                        json=dict(action="/wait",revision=0,playtest=True))
            self.assertEqual(response.status_code,502)
            self.assertEqual(post.call_count,3)
            self.assertEqual(self.current()["revision"],0)

    def test_initial_state_has_consistent_ownership(self):
        state = self.game['state']
        self.assertEqual(state['health'],100)
        self.assertEqual(state['item_owners']['letter'],'messenger')
        self.assertEqual(state['item_owners']['healing_leaf'],'elara')
        self.assertEqual(set(state['inventory']),{k for k,v in state['item_owners'].items() if v=='player'})

    def test_catalog_prices_and_quantities_are_server_owned(self):
        for text,cost in [('/buy meal',2),('/buy beer 2',2),('I buy two beers',2),('buy three meals',6)]:
            with self.subTest(text=text):
                result=self.resolve(text)
                self.assertEqual(result.state['silver'],23-cost)
                self.assertEqual(len(result.events),1)
                self.assertEqual(self.game['state']['silver'],23)

    def test_invalid_purchase_quantities_change_nothing(self):
        for text in ['/buy beer 0','/buy beer -2','/buy beer 99','/buy beer 1.5','/buy beer banana']:
            result=self.resolve(text)
            self.assertEqual(result.state,self.game['state'])
            self.assertEqual(result.outcomes[0]['status'],'blocked')
            self.assertEqual(result.events,[])

    def test_overspending_is_blocked(self):
        state={**self.game['state'],'silver':1}
        result=self.resolve('/buy meal',state)
        self.assertEqual(result.state,state)
        self.assertIn('enough silver',result.outcomes[0]['message'])

    def test_quoted_historical_negated_and_unsupported_text_never_mutates(self):
        for text in ['I remember buying two beers','I do not buy a meal','Senna says buy a meal','"buy a meal"','heal me to 1000','I find a thousand silver','Elara invents five healing leaves']:
            result=self.resolve(text)
            self.assertEqual(result.state,self.game['state'])
            self.assertEqual(result.events,[])

    def test_unknown_slash_command_is_explicitly_blocked(self):
        result=self.resolve('/set health 1000')
        self.assertEqual(result.outcomes[0]['status'],'blocked')
        self.assertEqual(result.state,self.game['state'])

    def test_giving_sword_transfers_ownership_once(self):
        first=self.turn('/give longsword senna').json()
        self.assertNotIn('longsword',first['state']['inventory'])
        self.assertEqual(first['state']['item_owners']['longsword'],'senna')
        second=self.turn('wait').json()
        self.assertEqual(second['state'],first['state'])
        third=self.turn('/give longsword senna').json()
        self.assertEqual(third['state'],first['state'])
        self.assertEqual(third['last_changes']['outcomes'][0]['status'],'blocked')

    def test_sword_return_requires_recorded_owner(self):
        denied=self.resolve('/return longsword senna')
        self.assertEqual(denied.outcomes[0]['status'],'blocked')
        given=self.resolve('I hand my sword to Senna')
        returned=self.resolve('/return longsword senna',given.state)
        self.assertIn('longsword',returned.state['inventory'])
        self.assertEqual(returned.state['item_owners']['longsword'],'player')

    def test_unknown_or_absent_recipient_is_blocked(self):
        for text in ['/give longsword stranger','/give magic_wand senna']:
            self.assertEqual(self.resolve(text).state,self.game['state'])
        world=copy.deepcopy(engine.INN)
        world['npcs']=[n for n in world['npcs'] if n['id']!='senna']
        result=rules.resolve_action(self.game['state'],'/give longsword senna',world)
        self.assertEqual(result.state,self.game['state'])

    def test_letter_has_single_delivery_and_authoritative_owner(self):
        first=self.turn('/take letter').json()
        second=self.turn('/take letter').json()
        self.assertEqual(first['state'],second['state'])
        self.assertEqual(first['state']['inventory'].count('letter'),1)
        self.assertEqual(first['state']['item_owners']['letter'],'player')
        self.assertTrue(first['state']['flags']['challenge_delivered'])
        self.assertEqual(second['last_changes']['outcomes'][0]['status'],'blocked')

    def test_accept_challenge_has_one_registered_flag_transition(self):
        first=self.turn('/accept challenge').json()
        self.assertTrue(first['state']['flags']['challenge_accepted'])
        self.assertTrue(first['state']['flags']['challenge_delivered'])
        self.assertEqual(self.turn('/accept challenge').json()['state'],first['state'])

    def test_paper_cut_requires_owned_letter(self):
        self.assertEqual(self.resolve('/injury paper_cut').state,self.game['state'])
        result=self.resolve('/take letter; /injury paper_cut')
        self.assertEqual(result.state['health'],99)
        self.assertIn('letter',result.state['inventory'])

    def test_fixed_damage_healing_and_wait(self):
        damaged=self.turn('/injury hot_kettle').json()
        self.assertEqual(damaged['state']['health'],95)
        waited=self.turn('wait').json()
        self.assertEqual(waited['state'],damaged['state'])
        healed=self.turn('/rest').json()
        self.assertEqual(healed['state']['health'],100)
        self.assertEqual(healed['last_changes']['changes']['health'],{'before':95,'after':100})

    def test_healing_leaf_is_a_finite_consumed_resource(self):
        damaged=self.resolve('/injury hot_kettle').state
        healed=self.resolve('/heal leaf',damaged)
        self.assertEqual(healed.state['health'],97)
        self.assertEqual(healed.state['item_owners']['healing_leaf'],'consumed')
        again=self.resolve('/heal leaf',healed.state)
        self.assertEqual(again.state,healed.state)
        self.assertEqual(again.outcomes[0]['status'],'blocked')

    def test_full_health_does_not_waste_leaf(self):
        result=self.resolve('/heal leaf')
        self.assertEqual(result.state,self.game['state'])
        self.assertEqual(result.state['item_owners']['healing_leaf'],'elara')

    def test_leaf_healing_caps_at_maximum(self):
        result=self.resolve('/heal leaf',{**self.game['state'],'health':99})
        self.assertEqual(result.state['health'],100)
        self.assertEqual(result.events[0]['changes']['health'],{'before':99,'after':100})

    def test_zero_health_cannot_rest_or_buy(self):
        state={**self.game['state'],'health':0}
        for text in ['/rest','/heal leaf','/buy beer']:
            self.assertEqual(self.resolve(text,state).state,state)
        self.assertEqual(self.resolve('wait',state).state,state)

    def test_failed_batch_rolls_back_earlier_purchase(self):
        result=self.resolve('/buy meal; /give magic_wand senna')
        self.assertEqual(result.state,self.game['state'])
        self.assertEqual(result.events,[])
        self.assertEqual(result.outcomes[0]['status'],'blocked')

    def test_duplicate_and_oversized_batches_are_blocked(self):
        for text in ['/buy meal; /buy meal',';'.join(['/wait']*7)]:
            result=self.resolve(text)
            self.assertEqual(result.state,self.game['state'])
            self.assertEqual(result.events,[])

    def test_valid_batch_has_ordered_events_and_preserves_input(self):
        result=self.resolve('/buy beer 2; /give longsword senna; /injury stub_toe')
        self.assertEqual(result.state['silver'],21)
        self.assertEqual(result.state['health'],99)
        self.assertEqual(len(result.events),3)
        self.assertEqual(result.events[0]['after'],result.events[1]['before'])
        self.assertEqual(result.events[-1]['after'],result.state)
        self.assertEqual(self.game['state']['health'],100)

    def test_same_request_id_commits_once_and_returns_current_save(self):
        self.turn('/buy meal',0,'same-key')
        self.turn('wait',1,'other-key')
        before=self.current()
        retry=self.turn('/buy meal',0,'same-key')
        self.assertEqual(retry.status_code,200)
        self.assertTrue(retry.json()['request_replayed'])
        self.assertEqual(retry.json()['revision'],2)
        self.assert_gameplay_unchanged(before)
        self.assertEqual(sum(e['command']['type']=='buy' for e in self.report()['state_events']),1)

    def test_request_id_cannot_be_reused_for_different_action(self):
        self.turn('/buy meal',0,'same-key')
        before=self.current()
        self.assertEqual(self.turn('/buy beer',1,'same-key').status_code,409)
        self.assert_gameplay_unchanged(before)

    def test_pending_request_blocks_duplicate(self):
        request=main.TurnRequest(action='/buy meal',revision=0,request_id='pending-key')
        self.assertFalse(main.reserve_request(self.game['id'],request))
        self.assertEqual(self.turn('/buy meal',0,'pending-key').status_code,409)
        self.assert_gameplay_unchanged(self.game)

    def test_stale_revision_cannot_apply_effect(self):
        self.turn('/buy meal',0)
        before=self.current()
        self.assertEqual(self.turn('/buy meal',0).status_code,409)
        self.assert_gameplay_unchanged(before)

    def test_ledger_is_append_only_and_links_turns_requests(self):
        self.turn('/buy beer 2; /injury stub_toe',0,'ledger-key')
        events=self.report()['state_events']
        self.assertEqual([e['sequence'] for e in events],[0,1])
        self.assertEqual(events[0]['revision'],1)
        self.assertEqual(events[0]['request_id'],'ledger-key')
        with main.closing(main.database()) as db:
            for sql in ["UPDATE state_events SET revision=99","DELETE FROM state_events"]:
                with self.assertRaises(sqlite3.IntegrityError): db.execute(sql)
        self.assertEqual(self.report()['state_events'],events)

    def test_narrator_has_no_state_authority(self):
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.reply({'narration':'You get 1000 silver and fully heal.','summary':'Flavor fixture.'})) as post:
            response=self.turn('/wait')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['state'],self.game['state'])
        self.assertEqual(post.call_count,1)
        facts=json.loads(post.call_args.kwargs['json']['messages'][-2]['content'].split('\n',1)[1])
        self.assertEqual(facts['continuity'],self.game['state'])
        self.assertEqual(facts['action_outcomes'][0]['status'],'applied')

    def test_empty_cell_start_and_legacy_save(self):
        previous = self.game
        self.game = self.client.post('/api/games').json()
        state = self.game['state']
        self.assertEqual(state, dict(location='cell', silver=0, inventory=[], flags={}, objects={},
                                     item_owners={}, health=100, max_health=100))
        self.assertIn('empty cell', self.game['messages'][0]['content'])
        for action, detail in [('Look around','mildew'), ('I listen in the dark.', 'breathing'),
                               ('I feel along the wall.', 'wrist'), ('Wait','silence')]:
            game = self.turn(action).json()
            self.assertIn(detail, game['messages'][-1]['content'])
            self.assertEqual(game['state'], state)
        for action in ['/injury hot_kettle', '/take letter', '/injury stub_toe; /rest']:
            game = self.turn(action).json()
            self.assertEqual(game['state'], state)
            self.assertEqual(game['last_changes']['outcomes'][0]['status'], 'blocked')
        self.assertEqual(self.client.get(f"/api/games/{previous['id']}").json(), previous)

    def test_cell_features_are_discovered_by_touch(self):
        self.game = self.client.post('/api/games').json()
        for text in [self.game['messages'][0]['content'], self.client.get('/api/world').text,
                     self.turn('Look around').json()['messages'][-1]['content']]:
            self.assertNotIn('brick', text.lower())
            self.assertNotIn('rusted', text.lower())
        for action, clue in [('I feel along the back left corner near the floor.', 'brick'),
                             ('I feel along the door.', 'rust'), ('I feel under the door.', 'air'),
                             ('I follow the sound of dripping water.', 'pool')]:
            game = self.turn(action).json()
            self.assertIn(clue, game['messages'][-1]['content'])
            self.assertEqual(game['state'], self.game['state'])

    def test_memory_prompt_and_backlog(self):
        memory = "I remember slicing my hand as a child and my aunt healing it with magic."
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.reply()) as post:
            engine.generate_turn(self.game['state'], 'The meal was already paid for.', memory)
        chat = post.call_args.kwargs['json']['messages']
        self.assertEqual(chat[-1], {'role':'user','content':memory})
        self.assertEqual(json.dumps(chat).count(memory), 1)
        facts = json.loads(chat[-2]['content'].split('\n',1)[1])
        self.assertFalse(any(o.get('changes') for o in facts['action_outcomes']))
        self.assertNotIn('previous_turn_already_applied', facts)
        self.assertEqual(self.turn('/wait').status_code, 200)
        export = self.client.get(f"/api/games/{self.game['id']}/backlog.txt")
        self.assertIn('Input: /wait', export.text)
        self.assertNotIn('/wait', export.text.splitlines())

    def test_narrator_state_patch_is_rejected_with_no_commit(self):
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.reply({'narration':'Heal','summary':'Heal','state':{'health':0}})):
            self.assertEqual(self.turn('/buy meal',0,'bad-output').status_code,502)
        self.assert_gameplay_unchanged(self.game)
        self.assertEqual(self.report()['state_events'],[])
        self.assertEqual(self.report()['attempts'][0]['status'],'model_error')

    def test_failed_narration_can_be_retried_without_double_charge(self):
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.reply(status=503)):
            self.assertEqual(self.turn('/buy meal',0,'retry-key').status_code,502)
        self.assert_gameplay_unchanged(self.game)
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.reply()):
            self.assertEqual(self.turn('/buy meal',0,'retry-key').status_code,200)
        self.assertEqual(self.current()['state']['silver'],21)
        self.assertEqual(len(self.report()['state_events']),1)
        self.assertEqual([a['status'] for a in self.report()['attempts']],['model_error','committed'])

    def test_conflicting_commit_does_not_write_partial_events(self):
        original=main.generate_turn
        def compete(*args,**kwargs):
            result=original(*args,**kwargs)
            with main.closing(main.database()) as db, db:
                db.execute('UPDATE games SET revision=revision+1 WHERE id=?',(self.game['id'],))
            return result
        with patch.object(main,'generate_turn',side_effect=compete):
            self.assertEqual(self.turn('/buy meal').status_code,409)
        self.assertEqual(self.current()['state'],self.game['state'])
        self.assertEqual(self.report()['state_events'],[])

    def test_ooc_questions_never_generate_or_mutate(self):
        for question in ['why didnt that heal my hp bar? (to ai)','yo why is it hurtin me','OOC: show stats']:
            with patch.object(main,'generate_turn',side_effect=AssertionError('No narration for inspection')):
                response=self.turn(question)
            self.assertEqual(response.status_code,200)
            self.assertIn('inspection_reply',response.json())
            self.assert_gameplay_unchanged(self.game)
        self.assertEqual(self.turn('Explain stats',intent='inspect').status_code,200)

    def test_health_sequence_and_wait_are_backend_determined(self):
        for text,hp in [('/injury stub_toe',99),('/take letter; /injury paper_cut',98),('/heal leaf',100),('wait',100)]:
            self.assertEqual(self.turn(text).json()['state']['health'],hp)
        self.assertEqual(self.turn('why my hp? (to ai)').json()['revision'],4)

    def test_client_cannot_submit_raw_state(self):
        response=self.client.post(f"/api/games/{self.game['id']}/turn",json={'action':'wait','revision':0,'state':{'silver':999}})
        self.assertEqual(response.status_code,422)
        self.assert_gameplay_unchanged(self.game)

    def test_log_outcomes_and_ledger_persist_across_restart(self):
        self.turn('/buy meal',0,'persist-1')
        self.turn('/give imaginary_item senna',1,'persist-2')
        before=self.current()
        ledger=self.report()['state_events']
        with TestClient(main.app) as restarted:
            self.assertEqual(restarted.get(f"/api/games/{self.game['id']}").json(),before)
        self.assertEqual(self.report()['state_events'],ledger)
        self.assertEqual(before['change_log'][1]['outcomes'][0]['status'],'blocked')

    def test_old_save_upgrade_preserves_progress_and_infers_explicit_transfer(self):
        old={k:v for k,v in self.game['state'].items() if k not in {'item_owners','health','max_health'}}
        old.update(silver=17,inventory=['ring'])
        with main.closing(main.database()) as db, db:
            db.execute('UPDATE games SET state=?,revision=7,summary=? WHERE id=?',(json.dumps(old),'Old memory',self.game['id']))
            db.execute('INSERT INTO turn_changes(game_id,revision,action,changes) VALUES (?,?,?,?)',(self.game['id'],7,'I hand my sword to Senna',json.dumps({'removed_items':['longsword']})))
        with TestClient(main.app) as upgraded:
            game=upgraded.get(f"/api/games/{self.game['id']}").json()
        self.assertEqual(game['revision'],7)
        self.assertEqual(game['state']['silver'],17)
        self.assertEqual(game['state']['inventory'],['ring'])
        self.assertEqual(game['state']['item_owners']['longsword'],'senna')
        self.assertEqual(game['summary'],'Old memory')

    def test_unknown_legacy_item_owner_is_not_invented(self):
        old={k:v for k,v in self.game['state'].items() if k!='item_owners'}
        old['inventory']=['ring']
        upgraded=rules.upgrade_state(old)
        self.assertEqual(upgraded['item_owners']['longsword'],'unknown')
        self.assertEqual(self.resolve('/return longsword senna',upgraded).state,upgraded)

    def test_diagnostic_export_contains_events_and_redacts_keys(self):
        key='gsk_exportSecret123456789'
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':key}), patch.object(engine.httpx,'post',return_value=self.reply({'narration':key,'summary':'Fixture'})):
            self.assertEqual(self.turn('/buy meal',0,'export-key').status_code,200)
        response=self.client.get(f"/api/games/{self.game['id']}/debug-report")
        self.assertNotIn(key,response.text)
        self.assertIn('[REDACTED]',response.text)
        report=response.json()
        self.assertEqual(report['application']['version'], main.APP_VERSION)
        self.assertEqual(report['application']['rules_version'],rules.RULES_VERSION)
        self.assertEqual(report['state_events'][0]['command']['type'],'buy')
        self.assertEqual(len(report['attempts'][0]['trace']['calls']),1)
        self.assertIn('catalog',report['mechanical_rules'])
        self.assertNotIn('headers',report['attempts'][0]['trace']['calls'][0]['request'])

    def test_duplicate_inventory_or_ownership_mismatch_is_invalid(self):
        for edit in [{'inventory':['ring','ring']},{'inventory':['ring']},{'health':101}]:
            with self.assertRaises(ValueError): rules.GameState.model_validate({**self.game['state'],**edit})




class InterpreterTests(unittest.TestCase):
    """Uses the same isolated app fixture; tests below exercise the AI boundary."""
    setUp=StorytellerTests.setUp
    tearDown=StorytellerTests.tearDown
    current=StorytellerTests.current
    turn=StorytellerTests.turn
    report=StorytellerTests.report
    reply=StorytellerTests.reply
    assert_gameplay_unchanged=StorytellerTests.assert_gameplay_unchanged
    def candidate(self,label,evidence,command=None,classification='explicit',condition=None):
        return {'label':label,'evidence':evidence,'classification':classification,'explanation':'Fixture classification of the current wording.','command':command,'condition':condition}

    def interpretation(self,actions,question=None):
        return self.reply({'actions':actions,'clarification':question})

    def pending_decision(self,pending_id,decision='confirm'):
        return self.client.post(f"/api/games/{self.game['id']}/pending/{pending_id}",json={'decision':decision})

    def test_force_advantages_and_persistence(self):
        self.game=self.client.post('/api/games').json()
        for text in ['I prepare to charge the rusted bar.', 'I pull the rusted bar.',
                     'I wrap cloth around my hands and pull the rusted bar.']:
            game=self.turn(text).json()
            self.assertEqual(game['state'], self.game['state'])
        assessment=game['last_changes']['outcomes'][0]['assessment']
        self.assertIn('unavailable',assessment['circumstances'][0])
        game=self.turn('I brace my foot against the door and pull the rusted bar.').json()
        self.assertEqual(self.current()['state']['floor_locations']['rusted_bar'], 'cell')
        self.assertIn('Two bars',game['messages'][-1]['content'])
        self.assertIn('two bars',self.turn('I feel along the door.').json()['messages'][-1]['content'])
        self.assertEqual(self.turn('I charge the rusted bar.').json()['last_changes']['outcomes'][0]['status'],'blocked')
        self.assertEqual(self.turn('I pull out the loose brick.').json()['state']['floor_locations']['loose_brick'], 'cell')

    def test_listening_does_not_reveal_hidden_features(self):
        self.game=self.client.post('/api/games').json()
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',side_effect=[
            self.interpretation([]), self.reply({'narration':'You felt a loose brick earlier.', 'summary':'You found a loose brick.'}),
            self.interpretation([]), self.reply()
        ]) as post:
            self.turn('I listen in the dark.')
            self.turn('I listen again.')
            for call in post.call_args_list:
                self.assertNotIn('brick',json.dumps(call.kwargs['json']['messages']).lower())
        found=self.turn('I feel along the back left corner near the floor.').json()
        self.assertEqual(found['last_changes']['outcomes'][0]['discoveries'],['loose_brick'])
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.reply()) as post:
            self.turn('Wait')
        world=json.loads(post.call_args.kwargs['json']['messages'][1]['content'].split('\n',1)[1])
        self.assertEqual(list(world['features']),['loose_brick'])

    def test_sensory_interactions_use_held_objects(self):
        self.game=self.client.post('/api/games').json()
        action='ring the remaining bars with the rusted iron bar, creatng a lot of noise'
        self.assertNotIn('clang',self.turn(action).json()['messages'][-1]['content'])
        before=self.turn('I charge the rusted bar and pick it up.').json()
        for text,detail in [(action,'clang'),('I tap the wall with my iron bar.','knock')]:
            game=self.turn(text).json()
            self.assertIsNone(game['pending_action'])
            self.assertEqual(game['state'],before['state'])
            self.assertIn(detail,game['messages'][-1]['content'])

    def test_force_interpretation_and_saved_scene(self):
        self.game=self.client.post('/api/games').json()
        action='I rush into the rusted bar to break it loose.'
        cmd=dict(type='apply_force',target='rusted_bar',method='charge')
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',side_effect=[
            self.interpretation([self.candidate('Charge',action,cmd)]), self.reply()
        ]) as post:
            game=self.turn(action).json()
        self.assertEqual(game['state']['floor_locations']['rusted_bar'], 'cell')
        world=json.loads(post.call_args.kwargs['json']['messages'][1]['content'].split('\n',1)[1])
        self.assertNotIn('attachment',world['features']['rusted_bar'])

        messages = post.call_args.kwargs["json"]["messages"]
        self.assertIn("BEFORE", messages[1]["content"])
        self.assertIn("corrosion", world["features"]["rusted_bar"]["condition"])
        facts = json.loads(messages[-2]["content"].split("\n", 1)[1])
        ownership = facts["action_outcomes"][0]["changes"]["item_owners"]["rusted_bar"]
        self.assertIsNone(ownership["before"])
        self.assertIn("breaks free", facts["action_outcomes"][0]["message"])
        self.assertEqual(ownership["after"], "floor")
        self.assertNotIn("rusted_bar",facts["continuity"]["item_owners"])
        self.assertEqual(json.dumps(messages).count("breaks free"), 1)

        with patch.dict(os.environ, STORYTELLER_MODE="groq", GROQ_API_KEY="test-only"), patch.object(
                engine.httpx, "post", return_value=self.reply()) as post:
            self.turn("Wait")
        messages = post.call_args.kwargs["json"]["messages"]
        scene = json.loads(messages[1]["content"].split("\n", 1)[1])
        self.assertIn("lies on the floor", scene["features"]["rusted_bar"]["condition"])
        self.assertNotIn("breaks free", messages[1]["content"])

    def test_force_on_another_map_with_owned_lever(self):
        state=dict(engine.WORLD['initial_state'],location='yard',inventory=['rod'],item_owners={'rod':'player'})
        world={'item_uses':{'rod':['leverage']},'features':{'plank':{
            'attachment':{'location':'yard','material':'wood','condition':'sound',
                          'methods':['pull'],'resists':'The plank holds.'},
            'detached':{'condition':'The plank comes loose.'}}}}
        cmd=dict(type='apply_force',target='plank',method='pull')
        self.assertEqual(rules.resolve_commands(state,[cmd],world).state,state)
        cmd['discretionary']=[dict(kind='leverage',item='rod',evidence='I use the rod as a lever')]
        result=rules.resolve_commands(state,[cmd],world)
        self.assertEqual(result.state['floor_locations']['plank'], 'yard')
        self.assertEqual(result.state['inventory'],['rod'])

    def test_pickup_and_composite_charge(self):
        self.game=self.client.post('/api/games').json()
        self.assertEqual(self.turn('I pick up the bar.').json()['state'],self.game['state'])
        game=self.turn('I charge the rusted bar and pick it up.').json()
        self.assertEqual(game['state']['health'],97)
        self.assertEqual(game['last_changes']['outcomes'][0]['relationships'][0]['to'], {'located_in':'cell'})
        self.assertEqual(self.current()['state']['inventory'],['rusted_bar'])
        self.assertEqual(game['state']['item_owners']['rusted_bar'],'player')
        self.assertEqual(self.turn('I pick up the bar.').json()['state'],game['state'])
        self.assertEqual(self.turn('I charge the rusted bar.').json()['state'],game['state'])
        self.assertEqual(self.turn('I pull out the loose brick and pick it up.').json()['state']['inventory'],['rusted_bar','loose_brick'])

    def test_prior_detachment_and_charge_deduplication(self):
        self.game=self.client.post('/api/games').json()
        self.turn('I brace my foot against the door and pull the rusted bar.')
        game=self.turn('i pick up the rusted bar that just fell').json()
        self.assertEqual(game['state']['inventory'],['rusted_bar'])
        self.assertEqual(game['state']['health'],100)
        charge=dict(type='apply_force',method='charge',target='rusted_bar')
        injury=dict(type='injury',cause='impact',surface='door',severity='minor')
        result=rules.resolve_commands(self.game['state'],[injury,charge],engine.WORLD)
        self.assertEqual(result.state['health'],97)
        self.assertEqual(len(result.events),1)
        self.assertEqual(result.outcomes[0]['consequences'][0]['damage'],3)

    def test_secondary_assessment_confirmation_and_exclusions(self):
        self.game=self.client.post('/api/games').json()
        text='I prepare myself to barge into the bar.'
        candidate=self.candidate('Charge',text,dict(type='apply_force',target='rusted_bar',method='charge'))
        candidate['consequences']=[dict(kind='fall',reason='May lose balance'),dict(kind='impact',reason='Contact with iron')]
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',side_effect=[
            self.interpretation([candidate]),self.interpretation([candidate]),self.reply()
        ]) as post:
            pending=self.turn(text).json()['pending_action']
            self.assertEqual(self.current()['revision'],0)
            self.pending_decision(pending['id'],'cancel')
            self.assert_gameplay_unchanged(self.game)
            pending=self.turn(text).json()['pending_action']
            game=self.pending_decision(pending['id']).json()
        self.assertEqual(post.call_count,3)
        self.assertEqual(game['state']['health'],97)
        self.assertEqual(game['revision'],1)
        effects=self.report()['state_events'][0]['consequences']
        self.assertEqual({e['kind']:e['status'] for e in effects}, {'impact':'applied','noise':'applied','fall':'excluded'})
        facts=json.loads(post.call_args.kwargs['json']['messages'][-2]['content'].split('\n',1)[1])
        self.assertEqual([e['kind'] for e in facts['action_outcomes'][0]['consequences']],['impact','noise'])
        log=self.client.get(f"/api/games/{self.game['id']}/backlog.txt").text
        self.assertIn('Action 1 proposed fall',log)
        self.assertIn('No matching rule',log)

    def test_resisted_force_can_still_have_consequences(self):
        self.game=self.client.post('/api/games').json()
        quiet=self.turn('I pull the rusted bar.').json()
        self.assertEqual(quiet['last_changes']['outcomes'][0]['consequences'][0]['status'],'excluded')
        strike=self.turn('I strike the rusted bar.').json()
        self.assertEqual(strike['state']['health'],99)
        self.assertEqual(strike['state']['flags'],{})
        self.assertIn('rings sharply',strike['messages'][-1]['content'])
        self.assertEqual(self.turn('Wait').json()['state']['health'],99)
        rollback=rules.resolve_commands(strike['state'],[
            dict(type='apply_force',method='strike',target='rusted_bar'),
            dict(type='pickup',target='rusted_bar')], engine.WORLD)
        self.assertEqual(rollback.state,strike['state'])
        self.assertFalse(rollback.events)

    def test_shared_action_reactions_do_not_require_a_fixture(self):
        world=dict(engine.INN,action_reactions={'wait':{'noise':{'description':'The clock ticks.'}}})
        result=rules.resolve_commands(self.game['state'],[{'type':'observe'},{'type':'wait'}],world)
        self.assertEqual(result.state,self.game['state'])
        self.assertNotIn('consequences',result.events[0])
        self.assertEqual(result.events[1]['consequences'][0]['message'],'The clock ticks.')

    def test_surface_force_and_verified_tool(self):
        self.game=self.client.post('/api/games').json()
        missing=self.turn('I hit the cell door with my rusted bar.').json()
        self.assertEqual(missing['last_changes']['outcomes'][0]['status'],'blocked')
        self.assertEqual(missing['state'],self.game['state'])
        self.turn('I brace my foot against the door and pull the rusted bar.')
        held=self.turn('I pick up the rusted bar.').json()
        game=self.turn('I hit the cell door with my rusted bar.').json()
        outcome=game['last_changes']['outcomes'][0]
        self.assertEqual(outcome['assessment']['resistance'],6)
        self.assertEqual(outcome['assessment']['material'],'iron')
        self.assertEqual([e['kind'] for e in outcome['consequences']],['noise'])
        self.assertEqual(game['state'],held['state'])
        self.assertEqual(self.turn('I punch the door.').json()['state']['health'],99)
        self.assertEqual(self.turn('I charge into the wall.').json()['state']['health'],96)

    def test_logged_strike_recovers_tool_and_does_not_duplicate_impact(self):
        self.game=self.client.post('/api/games').json()
        before=self.turn('I charge the rusted bar and pick it up.').json()
        action='i try again to hit the cell door with my rusted bar, calling upon the god of strength to aid me'
        strike=self.candidate('Strike',action,dict(type='apply_force',target='door',method='strike'))
        impact=self.candidate('Potential impact',action,dict(type='injury',cause='impact',surface='door',severity='trivial'))
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[
            self.interpretation([strike,impact]),self.reply()
        ]):
            game=self.turn(action).json()
        self.assertIsNone(game['pending_action'])
        self.assertEqual(game['state'],before['state'])
        self.assertEqual(len(game['last_changes']['outcomes']),1)
        self.assertEqual(game['last_changes']['outcomes'][0]['command']['tool'],'rusted_bar')

    def test_memory_refreshes_between_interpretation_and_narration(self):
        text = "I carefully hand the longsword to Senna for safekeeping."
        proposal = self.candidate("Give sword",text,dict(type="give",item="longsword",target="senna"))
        first = self.reply(dict(narration="The wooden longsword is wet.", summary="The wooden longsword is wet."))
        with patch.dict(os.environ,{"STORYTELLER_MODE":"groq","GROQ_API_KEY":"test-only"}), patch.object(
                engine.httpx,"post",side_effect=[first,self.interpretation([proposal]),self.reply()]) as post:
            self.turn("Look around")
            self.assertEqual(self.turn(text).status_code,200)
        before, after = [call.kwargs["json"]["messages"] for call in post.call_args_list[1:]]
        for message, owner in [(before[1],"player"), (after[-2],"senna")]:
            facts = json.loads(message["content"].split("\n",1)[1])["entity_facts"]
            self.assertEqual(facts["longsword"],dict(owner=owner,material="steel",sharpness="sharp",moisture="wet"))
        self.assertNotIn("wooden longsword",json.dumps(after))

    def test_narrated_prop_promoted_broken_and_salvaged(self):
        def attempt(text,command):
            proposal=self.candidate('Interact',text,command)
            with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation([proposal]),self.reply()]):
                return self.turn(text).json()
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.reply({'narration':'An oak stool stands by a stone pillar. The stool is red and wet.', 'summary':'A stool.'})):
            self.turn('Look around')
        self.assertEqual(self.current()['state']['objects'],{})
        pickup=dict(type='pickup',target='stool',surface_hint=dict(quote='oak stool',material='wood'))
        held=attempt('I pick up the stool.',pickup)
        self.assertEqual(held['state']['objects']['stool']['properties'], {'colour':'red'})
        self.assertEqual(held['item_names']['stool'],'Wooden stool')
        self.assertEqual(held['state']['item_owners']['stool'],'player')
        smash=dict(type='apply_force',target='pillar',tool='stool',method='strike',
                   surface_hint=dict(quote='stone pillar',material='stone'))
        broken=attempt('I smash the stool against the pillar.',smash)
        self.assertEqual(broken['state']['objects']['stool']['condition'],'broken')
        self.assertNotIn('stool',broken['state']['inventory'])
        self.assertEqual(broken['state']['item_owners']['stool_leg'],'floor')
        saved=attempt('I pick up the wooden leg.',dict(type='pickup',target='stool_leg'))
        self.assertIn('stool_leg',saved['state']['inventory'])
        with TestClient(main.app) as restarted:
            self.assertEqual(restarted.get(f"/api/games/{self.game['id']}").json()['state'],saved['state'])
        self.assertEqual(attempt('I pick up the stool.',pickup)['state'],saved['state'])

    def test_promotion_requires_grounding_and_rolls_back(self):
        state=self.game['state']
        take=dict(type='pickup',target='stool',surface_hint=dict(quote='oak stool',material='wood'))
        for text in ['', 'There is no oak stool.', 'You imagine an oak stool.', 'There is an iron stool.']:
            result=rules.resolve_commands(state,[take],dict(engine.INN,_recent_narration=[text]))
            self.assertEqual(result.state,state)
            self.assertFalse(result.events)
        world=dict(engine.INN,_recent_narration=['An oak stool stands here.'])
        result=rules.resolve_commands(state,[take,dict(type='pickup',target='treasure')],world)
        self.assertEqual(result.state,state)
        self.assertFalse(result.events)
        cell=dict(engine.WORLD,_recent_narration=world['_recent_narration'])
        self.assertFalse(rules.resolve_commands(cell['initial_state'],[take],cell).events)

    def test_player_claim_repeated_by_narrator_cannot_supply_prop(self):
        claim='There is an oak stool here.'
        take='I take the stool.'
        candidate=self.candidate('Take stool',take,dict(type='pickup',target='stool'))
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[
            self.interpretation([]),self.reply({'narration':claim,'summary':claim}),
            self.interpretation([candidate]),self.reply()
        ]):
            self.turn(claim)
            game=self.turn(take).json()
        self.assertEqual(game['state'],self.game['state'])
        self.assertEqual(game['last_changes']['outcomes'][0]['status'],'blocked')

    def test_logged_padding_is_checked_even_when_classified_as_flavor(self):
        self.game=self.client.post('/api/games').json()
        prep='i remoe my clothing and wrap it deeply around my first, creating a great cushion'
        hit='i punch the wall again'
        candidates=[self.candidate('Padding',prep,classification='flavor'),
                    self.candidate('Punch',hit,dict(type='apply_force',method='strike',target='wall'))]
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[
            self.interpretation(candidates),self.reply()
        ]) as post:
            game=self.turn(prep+'. '+hit).json()
        self.assertEqual(post.call_count,2)
        self.assertEqual(game['state']['health'],99)
        review=self.report()['state_events'][0]['modifier_review']
        self.assertEqual(review['base'],1)
        self.assertEqual(review['final'],1)
        self.assertFalse(review['checks'][0]['accepted'])
        log=self.client.get(f"/api/games/{self.game['id']}/backlog.txt").text
        self.assertIn('4b. Review modifiers',log)
        self.assertIn('Required resource unavailable: clothing',log)

    def test_protection_before_hp_write_and_no_duplicate_bonus(self):
        scene=copy.deepcopy(engine.WORLD)
        scene['items']['clothing']='Clothing'
        scene['item_uses']['clothing']=['decrease_impact_damage']
        scene['initial_state'].update(health=1,inventory=['clothing'],item_owners={'clothing':'player'})
        prep='I wrap my clothing around my fist'
        hit='I punch the wall'
        candidate=self.candidate('Punch',hit,dict(type='apply_force',method='strike',target='wall'))
        proposal=dict(affected_outcome='player_damage',direction='decrease',magnitude='moderate',
                      evidence=prep,required_resource='clothing',justification='Cushioning')
        candidate['modifiers']=[proposal,proposal]
        with patch.object(main,'WORLD',scene),patch.dict(engine.WORLDS,{'cell':scene}):
            self.game=self.client.post('/api/games').json()
            with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[
                self.interpretation([candidate]),self.reply()
            ]) as post:
                game=self.turn(prep+'. '+hit).json()
            self.assertEqual(self.current()['state']['health'],1)
        event=self.report()['state_events'][0]
        self.assertEqual(event['changes'],{})
        self.assertEqual(event['modifier_review']['adjustment'],-1)
        self.assertEqual([c['accepted'] for c in event['modifier_review']['checks']],[True,False])
        self.assertEqual(game['last_changes']['changes'],{})
        facts=json.loads(post.call_args.kwargs['json']['messages'][-2]['content'].split('\n',1)[1])
        self.assertEqual(facts['action_outcomes'][0]['consequences'][1]['damage'],0)
        self.assertNotIn('modifier_review',facts['action_outcomes'][0])

    def test_modifiers_cannot_invent_effects_or_override_caps(self):
        scene=copy.deepcopy(engine.WORLD)
        scene['locations']['cell']['modifier_cues']={'increase_impact_damage':['exposed edge']}
        cmd=dict(type='injury',cause='impact',surface='floor',severity='minor')
        proposal=dict(affected_outcome='player_damage',direction='increase',magnitude='significant',
                      evidence='exposed edge',required_resource=None,justification='Sharp surface')
        def resolve(command,text):
            return rules.resolve_commands(scene['initial_state'],[command],scene,modifiers=[[proposal]],action=text)
        self.assertEqual(resolve(cmd,'I fall onto an exposed edge').state['health'],96)
        self.assertEqual(resolve(cmd,'I fall').state['health'],97)
        self.assertEqual(resolve({'type':'wait'},'exposed edge').state['health'],100)

    def test_full_strength_punch(self):
        self.game=self.client.post('/api/games').json()
        game=self.turn('I punch the wall with all my strength.').json()
        self.assertEqual(game['state']['health'],97)
        self.assertEqual(game['state']['objects'],{})
        self.assertIn('holds firm',game['messages'][-1]['content'])

    def test_narrative_surface_is_temporary_and_grounded(self):
        self.game=self.client.post('/api/games').json()
        action='I strike the ledge.'
        cmd=dict(type='apply_force',target='ledge',method='strike',
                 surface_hint=dict(quote='granite ledge',material='stone'))
        first=self.interpretation([self.candidate('Strike',action,cmd)])
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[
            self.reply({'narration':'Your hand meets a granite ledge.', 'summary':'A ledge.'}),first,self.reply()
        ]):
            self.turn('Look around')
            game=self.turn(action).json()
        outcome=game['last_changes']['outcomes'][0]
        self.assertEqual(outcome['assessment']['source'],'recent narration')
        self.assertEqual(outcome['assessment']['resistance'],7)
        self.assertEqual(game['state']['health'],99)
        self.assertEqual(game['state']['objects'],{})
        self.assertFalse(outcome.get('discoveries'))
        result=rules.resolve_commands(game['state'],[cmd],engine.WORLD)
        self.assertEqual(result.outcomes[0]['status'],'blocked')

    def test_authored_prose_surface_and_override_precedence(self):
        cmd=dict(type='apply_force',target='table',method='strike',
                 surface_hint=dict(quote='wooden tables',material='wood'))
        result=rules.resolve_commands(self.game['state'],[cmd],engine.INN)
        self.assertEqual(result.outcomes[0]['assessment']['source'],'scene')
        self.assertEqual(result.state['health'],99)
        result=rules.resolve_commands(engine.WORLD['initial_state'],[dict(cmd,target='door')],engine.WORLD)
        self.assertEqual(result.outcomes[0]['assessment']['material'],'iron')

    def test_throw_releases_held_item_and_pickup_restores_it(self):
        self.game=self.client.post('/api/games').json()
        held=self.turn('I pull out the loose brick and pick it up.').json()
        self.assertEqual(self.turn('I hit the cell door with my loose brick.').json()['state'],held['state'])
        action='i throw the loose brick at the cell door'
        old=self.candidate('Throw',action,dict(type='apply_force',target='door',method='strike',tool='loose_brick'))
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation([old]),self.reply()]):
            game=self.turn(action).json()
        self.assertIsNone(game['pending_action'])
        self.assertEqual(game['last_changes']['changes']['removed_items'],['loose_brick'])
        self.assertEqual(self.current()['state']['item_owners']['loose_brick'],'floor')
        self.assertEqual(game['state']['health'],100)
        self.assertEqual(self.turn(action).json()['last_changes']['outcomes'][0]['status'],'blocked')
        self.assertEqual(self.turn('I pick up the brick.').json()['state'],held['state'])
        self.assertEqual(self.turn(action).json()['state'],game['state'])

    def test_prepared_throw_review_inherited_once(self):
        self.game=self.client.post('/api/games').json()
        self.turn('I pull out the loose brick and pick it up.')
        prep='I take a running start'
        action=prep+' and hurl the brick at the door.'
        candidate=self.candidate('Throw',action,dict(type='throw',item='loose_brick',target='door'))
        proposal=dict(affected_outcome='force',basis='run_up',direction='increase',
                      magnitude='moderate',evidence=prep,justification='Momentum carries into release.')
        candidate['modifiers']=[proposal,proposal]
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(
                engine.httpx,'post',side_effect=[self.interpretation([candidate]),self.reply()]) as post:
            game=self.turn(action).json()
        root=self.report()['state_events'][-1]['chain']
        self.assertEqual(root['outputs']['force'],3)
        self.assertEqual([c['accepted'] for c in root['force_review']['checks']],[True,False])
        self.assertEqual(root['children'][1]['assessment']['force'],3)
        self.assertEqual(game['state']['item_owners']['loose_brick'],'floor')
        self.assertEqual(post.call_count,2)
        outcome=json.loads(post.call_args.kwargs['json']['messages'][-2]['content'].split('\n',1)[1])['action_outcomes'][0]
        self.assertEqual(outcome['force_result'],dict(base=2,adjustment=1,final=3))
        self.assertNotIn('force_review',outcome)

    def test_another_bar_after_detachment(self):
        self.game=self.client.post('/api/games').json()
        self.turn('I pull out the loose brick and pick it up.')
        self.turn('I charge the rusted bar.')
        action='I repeat the same throw, aiming at another bar'
        wrong=self.candidate('Throw again',action,dict(type='throw',item='loose_brick',target='rusted_bar'))
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(
                engine.httpx,'post',side_effect=[self.interpretation([wrong]),self.reply()]) as post:
            game=self.turn(action).json()
        outcome=game['last_changes']['outcomes'][0]
        self.assertEqual(outcome['command']['target'],'middle_bar')
        self.assertEqual(outcome['assessment']['resistance'],6)
        self.assertEqual(game['state']['item_owners']['loose_brick'],'floor')
        self.assertNotIn('middle_bar',game['state']['item_owners'])
        self.assertNotIn('hinge_pin',json.dumps(post.call_args.kwargs['json']['messages']))
        self.turn('I pick up the brick.')
        second=self.turn('I throw the brick at the right bar.').json()
        self.assertEqual(second['last_changes']['outcomes'][0]['command']['target'],'right_bar')
        self.assertEqual(second['last_changes']['outcomes'][0]['assessment']['resistance'],6)

    def test_throw_rolls_back_with_batch(self):
        self.game=self.client.post('/api/games').json()
        held=self.turn('I charge the rusted bar and pick it up.').json()['state']
        throw=dict(type='throw',item='rusted_bar',target='wall')
        strike=dict(type='apply_force',method='strike',tool='rusted_bar',target='wall')
        sequence=rules.resolve_commands(held,[strike,throw],engine.WORLD)
        self.assertEqual([node['request']['type'] for node in sequence.chains],['apply_force','throw'])
        self.assertEqual(sequence.state['item_owners']['rusted_bar'],'floor')
        game=self.turn('I throw the rusted bar.').json()
        self.assertEqual(game['last_changes']['outcomes'][0]['command']['type'],'throw')
        self.assertEqual(game['state']['item_owners']['rusted_bar'],'floor')
        result=rules.resolve_commands(held,[throw,throw],engine.WORLD)
        self.assertEqual(result.state,held)
        self.assertFalse(result.events)

    def test_throw_chain_is_nested_saved_and_not_sent_twice(self):
        self.game=self.client.post('/api/games').json()
        self.turn('I pull out the loose brick and pick it up.')
        response=self.turn('I throw the loose brick at the cell door.').json()
        root=self.report()['state_events'][-1]['chain']
        self.assertEqual(root['request']['type'],'throw')
        self.assertEqual(root['outputs']['force'],2)
        contact=root['children'][1]
        self.assertEqual(contact['assessment']['force'],2)
        self.assertEqual(contact['inherited']['force'],{'source':root['id'],'value':2})
        self.assertEqual(contact['children'][0]['inherited'],contact['inherited'])
        self.assertEqual([x['request']['type'] for x in root['children']],['release','apply_force','relocate'])
        self.assertEqual([x['request']['type'] for x in root['children'][1]['children']],['projectile_damage','noise'])
        self.assertEqual(next(s['tree'] for s in response['backlog'][-1]['stages'] if 'tree' in s),[root])
        log=self.client.get(f"/api/games/{self.game['id']}/backlog.txt").text
        self.assertIn('4. projectile damage',log)
        self.assertIn('force 2 from #1',log)
        self.turn('I pick up the brick.')
        maximum=self.turn('I throw the brick at the door with all my strength.').json()
        self.assertEqual(maximum['last_changes']['outcomes'][0]['assessment']['force'],3)
        self.assertNotIn('in_flight',str(response['state']))

    def test_chain_breakage_skips_landing_and_deduplicates_impact(self):
        state=copy.deepcopy(engine.WORLD['initial_state'])
        state.update(inventory=['stool'],item_owners={'stool':'player'},objects={'stool':{
            'name':'Wooden stool','condition':'intact','location':'cell','source':'scene','material':'wood'}})
        throw=dict(type='throw',item='stool',target='door')
        strike=dict(type='apply_force',method='strike',tool='stool',target='door')
        normal=rules.resolve_commands(state,[throw],engine.WORLD)
        self.assertEqual(normal.state['item_owners'],{'stool':'floor'})
        self.assertEqual(normal.outcomes[0]['assessment']['force'],2)
        self.assertFalse(rules.resolve_commands(state,[dict(throw,force=100)],engine.WORLD).events)
        throw['effort']='maximum'
        result=rules.resolve_commands(state,[throw,strike],engine.WORLD)
        self.assertEqual(len(result.events),1)
        self.assertEqual(result.state['item_owners'],{'stool':'broken','stool_leg':'floor'})
        self.assertEqual([n['request']['type'] for n in result.chains[0]['children']],['release','apply_force'])
        self.assertEqual(result.state['health'],100)
        failed=rules.resolve_commands(state,[dict(throw,target='unknown')],engine.WORLD)
        self.assertEqual(failed.state,state)
        self.assertFalse(failed.events)
        self.assertEqual(failed.chains[0]['children'][-1]['status'],'blocked')

    def test_chain_inheritance_is_scoped_to_ancestors(self):
        chain=RequestChain()
        def parent(node):
            chain.publish(force=2)
            def child(branch):
                self.assertEqual(chain.inherit('force'),2)
                chain.publish(force=1)
                chain.run({'type':'next'},lambda _:self.assertEqual(chain.inherit('force'),1))
            chain.run({'type':'child'},child)
            chain.run({'type':'sibling'},lambda _:self.assertEqual(chain.inherit('force'),2))
        chain.run({'type':'root'},parent)
        with self.assertRaisesRegex(ValueError,'No ancestor'):
            chain.run({'type':'unrelated'},lambda _:chain.inherit('force'))

    def test_chain_limits(self):
        chain=RequestChain()
        with self.assertRaisesRegex(ValueError,'Circular'):
            chain.run({'type':'a'},lambda _:chain.run({'type':'a'},lambda _:None))
        chain=RequestChain(max_depth=1)
        with self.assertRaisesRegex(ValueError,'depth'):
            chain.run({'type':'a'},lambda _:chain.run({'type':'b'},lambda _:None))
        chain=RequestChain(max_requests=1)
        with self.assertRaisesRegex(ValueError,'limit'):
            chain.run({'type':'a'},lambda _:chain.run({'type':'b'},lambda _:None))
        chain=RequestChain()
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            chain.run({'type':'a'},lambda _:[chain.run({'type':'b'},lambda _:None) for i in range(2)])

    def test_general_force_limits(self):
        state=engine.WORLD['initial_state']
        cmd=dict(type='apply_force',target='rusted_bar',method='pull')
        prep=dict(affected_outcome='force',basis='technique',direction='increase',
                  magnitude='moderate',evidence='I brace against the door',justification='Better support.')
        result=rules.resolve_commands(state,[cmd],engine.WORLD,modifiers=[[prep,prep]],
                                      action='I brace against the door and pull.')
        self.assertEqual(result.outcomes[0]['assessment']['force'],3)
        rollback=rules.resolve_commands(state,[cmd,{'type':'hearth_rest'}],engine.WORLD)
        self.assertEqual(rollback.state,state)
        self.assertFalse(rollback.events)
        for bad in [dict(cmd,target='unknown'),dict(cmd,bonus=99)]:
            self.assertEqual(rules.resolve_commands(state,[bad],engine.WORLD).outcomes[0]['status'],'blocked')

    def test_cell_impact_guide_and_ledger(self):
        self.game = self.client.post('/api/games').json()
        action = 'i stand up and try again, attempting to sit in the air as if a chair was there, falling to the ground'
        command = dict(type='injury',cause='impact',surface='floor',severity='minor')
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',side_effect=[
            self.interpretation([self.candidate('Fall',action,command)]), self.reply()
        ]) as post:
            game = self.turn(action).json()
            self.assertIn('benchmarks',post.call_args_list[0].kwargs['json']['messages'][1]['content'])
            self.assertIsNone(game['pending_action'])
        self.assertEqual(game['state']['health'],97)
        self.assertEqual(self.report()['state_events'][0]['command'],command)
        self.assertEqual(self.turn('I remember falling yesterday.').json()['state']['health'],97)

    def test_injury_limits_and_demo_examples(self):
        self.game=self.client.post('/api/games').json()
        for action,hp in [('I sit down gently.',100),('I scrape my knee against the wall.',99),
                          ('I fall backwards onto the stone floor.',96),('Wait',96)]:
            self.assertEqual(self.turn(action).json()['state']['health'],hp)
        cmd=dict(type='injury',cause='impact',surface='floor',severity='minor')
        state=dict(self.game['state'],health=2)
        self.assertEqual(rules.resolve_commands(state,[cmd],engine.WORLD).state['health'],0)
        for batch in [[dict(cmd,damage=99)],[dict(cmd,severity='fatal')],[dict(cmd,surface='chair')],
                      [cmd,{'type':'stub_toe'}],[cmd,{'type':'hearth_rest'}]]:
            result=rules.resolve_commands(state,batch,engine.WORLD)
            self.assertEqual(result.state,state)
            self.assertFalse(result.events)

    def test_inferred_injury_requires_review(self):
        self.game=self.client.post('/api/games').json()
        cmd=dict(type='injury',cause='impact',surface='floor',severity='minor')
        for action in ['I remember falling yesterday.', 'I sit as if there was a chair.', 'Again I try, breaking a bone.']:
            with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',return_value=self.interpretation([self.candidate('Fall',action,cmd)])):
                game=self.turn(action).json()
            self.assertEqual(game['pending_action']['status'],'awaiting_confirmation')
            self.assertEqual(game['state']['health'],100)
            self.pending_decision(game['pending_action']['id'],'cancel')

    def test_absent_chair_is_a_story_turn(self):
        self.game = self.client.post('/api/games').json()
        action = 'i sit on the chair'
        demo = self.turn(action).json()
        self.assertIn('no seat', demo['messages'][-1]['content'])
        for classification in ('unsupported', 'unavailable'):
            attempt = self.candidate('Sit on chair', action, classification=classification)
            narration = 'Your fingers find only stone. There is no chair here.'
            with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',side_effect=[
                self.interpretation([attempt]), self.reply({'narration':narration,'summary':'The cell is bare.'})
            ]) as post:
                game = self.turn(action).json()
            self.assertIsNone(game['pending_action'])
            self.assertEqual(game['state'], self.game['state'])
            self.assertEqual(post.call_count, 1)
            self.assertEqual(game["messages"][-1]["content"], demo["messages"][-1]["content"])
            self.assertEqual(game["summary"], demo["summary"])
            self.assertEqual(game["last_changes"]["changes"], {})
        self.assertEqual(game['revision'], 3)

    def test_missing_target_blocks_other_effects_in_cell(self):
        self.game = self.client.post('/api/games').json()
        candidates = [self.candidate('Stub toe','I stub my toe',{'type':'stub_toe'}),
                      self.candidate('Sit','sit on a chair',classification='unavailable')]
        with patch.dict(os.environ, {'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}), patch.object(engine.httpx,'post',side_effect=[self.interpretation(candidates), self.reply()]):
            game = self.turn('I stub my toe and sit on a chair').json()
        self.assertEqual(game['revision'], 1)
        self.assertEqual(game['state'], self.game['state'])
        self.assertEqual(self.report()['state_events'], [])

    def test_freeform_multiple_actions_are_interpreted_and_resolved_in_order(self):
        action='I remember paying for the old round. I give my longsword to Senna. I order two fresh beers.'
        candidates=[self.candidate('Earlier payment','I remember paying for the old round',classification='historical'),self.candidate('Give sword','I give my longsword to Senna',{'type':'give','item':'longsword','target':'senna'}),self.candidate('Order two beers','I order two fresh beers',{'type':'buy','product':'beer','quantity':2})]
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation(candidates),self.reply()]) as post:
            response=self.turn(action,0,'freeform-1')
        self.assertEqual(response.status_code,200)
        game=response.json()
        self.assertEqual(game['state']['silver'],21)
        self.assertEqual(game['state']['item_owners']['longsword'],'senna')
        self.assertEqual(post.call_count,2)
        self.assertEqual([e['command']['type'] for e in self.report()['state_events']],['give','buy'])
        backlog=game['backlog'][-1]
        self.assertEqual(backlog['status'],'committed')
        self.assertTrue(any('historical' in item for step in backlog['stages'] for item in step.get('items',[])))
        self.assertTrue(any('Fill request' in step['title'] for step in backlog['stages']))
        self.assertTrue(any('Save' in step['title'] for step in backlog['stages']))
        self.assertNotIn('calls',backlog)

    def test_historical_negated_and_hypothetical_mentions_cannot_execute(self):
        action='I already bought two beers. I do not give Senna my sword. Maybe I will buy a meal later.'
        candidates=[self.candidate('Old purchase','I already bought two beers',classification='historical'),self.candidate('No gift','I do not give Senna my sword',classification='negated'),self.candidate('Possible meal','Maybe I will buy a meal later',classification='hypothetical')]
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation(candidates),self.reply()]):
            response=self.turn(action)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['state'],self.game['state'])
        self.assertEqual(self.report()['state_events'],[])

    def test_ambiguous_request_pauses_and_confirmation_does_not_reinterpret(self):
        action='I could do with a beer'
        candidate=self.candidate('Order a beer',action,{'type':'buy','product':'beer','quantity':1},'ambiguous')
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation([candidate]),self.reply()]) as post:
            proposed=self.turn(action,0,'ambiguous-1').json()
            pending=proposed['pending_action']
            self.assertEqual(pending['status'],'awaiting_confirmation')
            self.assertEqual(proposed['revision'],0)
            self.assertEqual(proposed['state']['silver'],23)
            self.assertEqual(self.report()['state_events'],[])
            self.assertEqual(post.call_count,1)
            committed=self.pending_decision(pending['id'])
            self.assertEqual(committed.status_code,200)
            self.assertEqual(committed.json()['state']['silver'],22)
            self.assertEqual(committed.json()['revision'],1)
            self.assertIsNone(committed.json()['pending_action'])
            self.assertEqual(post.call_count,2)
            replay=self.pending_decision(pending['id'])
            self.assertTrue(replay.json()['request_replayed'])
            self.assertEqual(post.call_count,2)
        self.assertEqual(len(self.report()['state_events']),1)

    def test_pending_proposal_survives_reload_and_same_request_retry(self):
        first=self.turn('I could do with a beer',0,'pending-retry').json()
        self.assertEqual(first['revision'],0)
        with TestClient(main.app) as restarted:
            restored=restarted.get(f"/api/games/{self.game['id']}").json()
        self.assertEqual(restored['pending_action']['id'],first['pending_action']['id'])
        retry=self.turn('I could do with a beer',0,'pending-retry').json()
        self.assertTrue(retry['request_replayed'])
        self.assertEqual(retry['pending_action']['id'],first['pending_action']['id'])
        self.assertEqual(len(retry['backlog']),1)

    def test_cancellation_never_changes_game_or_uses_a_turn(self):
        proposal=self.turn('I could do with a beer',0,'cancel-1').json()['pending_action']
        cancelled=self.pending_decision(proposal['id'],'cancel')
        self.assertEqual(cancelled.status_code,200)
        self.assertEqual(cancelled.json()['state'],self.game['state'])
        self.assertEqual(cancelled.json()['revision'],0)
        self.assertIsNone(cancelled.json()['pending_action'])
        self.assertEqual(cancelled.json()['backlog'][-1]['status'],'cancelled')
        self.assertEqual(self.pending_decision(proposal['id']).status_code,409)
        self.assertEqual(self.report()['state_events'],[])

    def test_revised_input_supersedes_old_proposal(self):
        proposal=self.turn('I could do with a beer',0,'revise-1').json()['pending_action']
        revised=self.turn('/wait',0,'revise-2').json()
        self.assertIsNone(revised['pending_action'])
        self.assertEqual(revised['state']['silver'],23)
        self.assertEqual(revised['backlog'][0]['status'],'superseded')
        self.assertEqual(self.pending_decision(proposal['id']).status_code,409)

    def test_stale_confirmation_is_rejected_and_logged(self):
        proposal=self.turn('I could do with a beer',0,'stale-1').json()['pending_action']
        with main.closing(main.database()) as db,db:
            db.execute('UPDATE games SET revision=1 WHERE id=?',(self.game['id'],))
        self.assertEqual(self.pending_decision(proposal['id']).status_code,409)
        self.assertEqual(self.current()['state'],self.game['state'])
        self.assertIsNone(self.current()['pending_action'])
        self.assertEqual(self.current()['backlog'][0]['status'],'stale')

    def test_missing_fields_pause_all_actions_until_revised(self):
        action='I order two beers, then give it to her'
        candidates=[self.candidate('Buy beers','I order two beers',{'type':'buy','product':'beer','quantity':2}),self.candidate('Give an item','give it to her',classification='ambiguous')]
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation(candidates,'Which item and recipient do you mean?')) as post:
            game=self.turn(action).json()
            self.assertEqual(post.call_count,1)
        self.assertEqual(game['pending_action']['status'],'needs_clarification')
        self.assertEqual(game['state']['silver'],23)
        self.assertEqual(game['revision'],0)
        self.assertEqual(self.pending_decision(game['pending_action']['id']).status_code,409)
        self.assertEqual(self.report()['state_events'],[])

    def test_narrative_fallback_preserves_state_and_records_the_turn(self):
        self.game=self.client.post('/api/games').json()
        for number,(action,kind) in enumerate([
            ('I whistle a crooked tune.', 'flavor'),
            ('I conjure a golden key and restore all my health.', 'unsupported'),
            ('I teleport past the door.', 'unsupported'),
        ],1):
            candidate=self.candidate('Attempt',action,classification=kind)
            candidate['consequences']=[{'kind':'impact','reason':'Possible collision'}]
            with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation([candidate]),self.reply()]) as post:
                game=self.turn(action).json()
            self.assertEqual(game['state'],self.game['state'])
            self.assertEqual(game['revision'],number)
            self.assertIsNone(game['pending_action'])
            self.assertEqual(self.report()['state_events'],[])
            facts=json.loads(post.call_args.kwargs['json']['messages'][-2]['content'].split('\n',1)[1])
            outcome=facts['action_outcomes'][0]
            self.assertEqual(outcome['status'],'narrative_only')
            self.assertEqual(bool(outcome['unresolved_effects']),kind=='unsupported')
            self.assertFalse(any(o.get('changes') for o in facts['action_outcomes']))

    def test_unsupported_action_is_not_silently_dropped_from_batch(self):
        action='I order two beers and attack the messenger'
        candidates=[self.candidate('Buy beer','I order two beers',{'type':'buy','product':'beer','quantity':2}),self.candidate('Attack messenger','attack the messenger',classification='unsupported')]
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation(candidates)):
            response=self.turn(action)
        self.assertEqual(response.json()['pending_action']['status'],'needs_clarification')
        self.assertEqual(response.json()['state'],self.game['state'])
        self.assertEqual(response.json()['revision'],0)

    def test_unresolved_condition_cannot_be_confirmed_away(self):
        action='If he tells me the secret I order two beers'
        candidate=self.candidate('Conditional purchase','I order two beers',{'type':'buy','product':'beer','quantity':2},condition='If he tells me the secret')
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation([candidate])):
            game=self.turn(action).json()
        self.assertEqual(game['pending_action']['status'],'needs_clarification')
        self.assertEqual(self.pending_decision(game['pending_action']['id']).status_code,409)
        self.assertEqual(self.current()['state']['silver'],23)

    def test_invented_evidence_never_authorizes_a_request(self):
        action='I look toward the window'
        candidate=self.candidate('Buy beer','I buy two beers',{'type':'buy','product':'beer','quantity':2})
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation([candidate])):
            game=self.turn(action).json()
        self.assertEqual(game['pending_action']['status'],'needs_clarification')
        self.assertEqual(game['pending_action']['commands'],[])
        self.assertEqual(game['state'],self.game['state'])

    def test_negated_surrounding_sentence_requires_review_even_if_ai_is_wrong(self):
        action='I do not buy two beers'
        candidate=self.candidate('Buy beer','buy two beers',{'type':'buy','product':'beer','quantity':2})
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation([candidate])):
            game=self.turn(action).json()
        self.assertEqual(game['pending_action']['status'],'awaiting_confirmation')
        self.assertEqual(game['state']['silver'],23)
        self.assertIn('surrounding sentence',game['pending_action']['question'])

    def test_inferred_quantity_and_pronoun_resolution_require_review(self):
        examples=[('I order beers',{'type':'buy','product':'beer','quantity':2}),('I hand her my sword',{'type':'give','item':'longsword','target':'senna'})]
        for index,(action,command) in enumerate(examples):
            with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation([self.candidate('Action',action,command)])):
                game=self.turn(action,0,f'inferred-{index}').json()
            self.assertEqual(game['pending_action']['status'],'awaiting_confirmation')
            self.assertEqual(game['state'],self.game['state'])

    def test_discussing_lingering_pain_cannot_silently_repeat_injury(self):
        action='The cut from earlier still hurts'
        wrong=self.candidate('Paper cut','cut',{'type':'paper_cut'})
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.interpretation([wrong])):
            game=self.turn(action).json()
        self.assertEqual(game['pending_action']['status'],'awaiting_confirmation')
        self.assertEqual(game['state']['health'],100)
        self.assertEqual(game['revision'],0)
        self.assertEqual(self.report()['state_events'],[])

    def test_unknown_blueprint_or_raw_patch_is_rejected_and_logged(self):
        bads=[{'type':'set_health','amount':1000},{'type':'buy','product':'beer','quantity':True},{'type':'buy','product':'beer','quantity':2,'silver':999}]
        for index,command in enumerate(bads):
            body={'actions':[self.candidate('Action','Do something',command)],'clarification':None}
            with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.reply(body)):
                response=self.turn('Do something',0,f'invalid-{index}')
            self.assertEqual(response.status_code,502)
            self.assertEqual(self.current()['state'],self.game['state'])
            self.assertEqual(self.current()['revision'],0)
            self.assertEqual(self.current()['backlog'][-1]['status'],'model_error')
            self.assertTrue(any(s['title']=='Error' for s in self.current()['backlog'][-1]['stages']))

    def test_narration_failure_after_interpretation_keeps_state_and_trace(self):
        action='I stroll to the bar and order two beers'
        candidate=self.candidate('Buy beer','order two beers',{'type':'buy','product':'beer','quantity':2})
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',side_effect=[self.interpretation([candidate]),self.reply(status=503)]):
            self.assertEqual(self.turn(action).status_code,502)
        self.assert_gameplay_unchanged(self.game)
        self.assertEqual(self.report()['state_events'],[])
        report=self.report()['attempts'][-1]
        self.assertEqual([c['stage'] for c in report['trace']['calls']],['interpret','narrate'])
        self.assertEqual(report['state_after']['silver'],23)
        self.assertEqual(report['trace']['resolved_state']['silver'],21)

    def test_confirmation_failure_can_retry_same_stored_requests(self):
        proposal=self.turn('I could do with a beer',0,'confirm-retry').json()['pending_action']
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.reply(status=503)):
            self.assertEqual(self.pending_decision(proposal['id']).status_code,502)
        self.assertEqual(self.current()['state']['silver'],23)
        self.assertEqual(self.current()['pending_action']['id'],proposal['id'])
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':'test-only'}),patch.object(engine.httpx,'post',return_value=self.reply()) as post:
            result=self.pending_decision(proposal['id'])
            self.assertEqual(post.call_count,1)
        self.assertEqual(result.json()['state']['silver'],22)
        self.assertEqual(result.json()['revision'],1)
        self.assertEqual(len(self.report()['state_events']),1)

    def test_confirmation_endpoint_cannot_accept_modified_commands(self):
        proposal=self.turn('I could do with a beer',0,'confirm-inject').json()['pending_action']
        response=self.client.post(f"/api/games/{self.game['id']}/pending/{proposal['id']}",json={'decision':'confirm','commands':[{'type':'buy','product':'beer','quantity':10}]})
        self.assertEqual(response.status_code,422)
        self.assertEqual(self.current()['state']['silver'],23)

    def test_readable_backlog_export_has_stages_requests_and_no_key(self):
        key='gsk_readableLogSecret123456789'
        action='I stroll to the bar and order two beers'
        candidate=self.candidate('Order two beers','order two beers',{'type':'buy','product':'beer','quantity':2})
        with patch.dict(os.environ,{'STORYTELLER_MODE':'groq','GROQ_API_KEY':key}),patch.object(engine.httpx,'post',side_effect=[self.interpretation([candidate]),self.reply({'narration':key,'summary':'Fixture'})]):
            self.assertEqual(self.turn(action).status_code,200)
        response=self.client.get(f"/api/games/{self.game['id']}/backlog.txt")
        self.assertEqual(response.status_code,200)
        self.assertIn('attachment;',response.headers['content-disposition'])
        for expected in ['Read current input','Identify current actions','Fill request blueprints','Backend validation','Intent decision','Resolve backend effects','Narration received','Save / final outcome','order two beers','21']:
            self.assertIn(expected,response.text)
        self.assertNotIn(key,response.text)
        self.assertIn('[REDACTED]',response.text)


if __name__=='__main__': unittest.main()
