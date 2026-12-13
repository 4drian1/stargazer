import json
import os
from pathlib import Path
import threading
import unittest
from datetime import datetime,timedelta
from unittest.mock import Mock,patch
import yaml

from full import daily_tarot_task as tarot,notification_journal as journal
from full.trial_migration import migrate


class NotificationsAndTarot(unittest.TestCase):
    def test_webhook_signature_success_rejection_and_timeout_without_network(self):
        import base64,hashlib,hmac,io
        from urllib.parse import urlsplit,parse_qs
        from full.push_config import send_dingtalk
        cfg=dict(channel='dingtalk',dingtalk_webhook='https://example.invalid/robot?access_token=fixture',dingtalk_secret='fixture-secret')
        captured=[]
        def transport(req,timeout):
            captured.append(req)
            return io.BytesIO(b'{"errcode":0}')
        with patch('full.push_config.time.time',return_value=1000),patch('full.push_config.urllib.request.urlopen',side_effect=transport):
            self.assertTrue(send_dingtalk('title','body',cfg)['ok'])
        query=parse_qs(urlsplit(captured[0].full_url).query)
        expected=base64.b64encode(hmac.new(b'fixture-secret',b'1000000\nfixture-secret',hashlib.sha256).digest()).decode()
        self.assertEqual(query['sign'],[expected]);self.assertEqual(query['timestamp'],['1000000'])
        self.assertEqual(json.loads(captured[0].data)['msgtype'],'markdown')
        with patch('full.push_config.urllib.request.urlopen',return_value=io.BytesIO(b'{"errcode":310000}')):
            self.assertFalse(send_dingtalk('title','body',cfg)['ok'])
        with patch('full.push_config.urllib.request.urlopen',side_effect=TimeoutError):
            self.assertTrue(send_dingtalk('title','body',cfg)['unknown'])

    def setUp(self):
        from rules_lab.paths import TMP
        TMP.mkdir(exist_ok=True)
        from uuid import uuid4
        self.root=TMP/'notification_tests'/uuid4().hex
        self.root.mkdir(parents=True)
        self.env=patch.dict(os.environ,{'STARGAZER_TRIAL_SHARED_STATE':str(self.root/'shared')})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.now=datetime(2026,12,1,9,tzinfo=tarot.ZONE)
        self.cfg=dict(push=dict(enabled=False,daily_tarot=dict(enabled=True,time='09:00',use_llm=False,persona='klein')))

    def test_due_restart_upgrade_and_disabled(self):
        sender=Mock(return_value=dict(ok=True))
        with patch('full.push_config.load',return_value=dict(channel='dingtalk')):
            self.assertEqual(tarot.tick(self.now,config=self.cfg,sender=sender,owner_check=lambda:False),'SENT')
            self.assertEqual(tarot.tick(self.now+timedelta(seconds=15),config=self.cfg,sender=sender,owner_check=lambda:False),'SENT')
            other=dict(push=dict(daily_tarot=dict(enabled=False,time='09:00')))
            self.assertEqual(tarot.tick(self.now+timedelta(days=1),config=other,sender=sender,owner_check=lambda:False),'NOT_DUE')
        self.assertEqual(sender.call_count,1)
        self.assertIn('娱乐性质',sender.call_args.args[1])

    def test_failure_is_not_delivered_and_can_retry_but_unknown_cannot(self):
        sender=Mock(side_effect=[dict(ok=False),dict(ok=True)])
        with patch('full.push_config.load',return_value=dict(channel='dingtalk')):
            self.assertEqual(tarot.tick(self.now,config=self.cfg,sender=sender,owner_check=lambda:False),'FAILED')
            self.assertEqual(journal.status('daily_tarot:2026-12-01'),'FAILED')
            self.assertEqual(tarot.tick(self.now,config=self.cfg,sender=sender,owner_check=lambda:False),'SENT')
            tomorrow=self.now+timedelta(days=1)
            uncertain=Mock(side_effect=TimeoutError)
            self.assertEqual(tarot.tick(tomorrow,config=self.cfg,sender=uncertain,owner_check=lambda:False),'UNKNOWN')
            tarot.tick(tomorrow,config=self.cfg,sender=uncertain,owner_check=lambda:False)
            self.assertEqual(uncertain.call_count,1)

    def test_weekend_wrong_time_and_production_owner_do_not_send(self):
        sender=Mock()
        for now in (self.now-timedelta(minutes=1),self.now+timedelta(days=4)):
            self.assertEqual(tarot.tick(now,config=self.cfg,sender=sender),'NOT_DUE')
        self.assertEqual(tarot.tick(self.now,config=self.cfg,sender=sender,owner_check=lambda:True),'PRODUCTION_OWNER')
        sender.assert_not_called()

    def test_ai_failure_invalid_text_timeout_and_import_failure_fall_back(self):
        import daily_tarot_v1 as original
        cfg=dict(push=dict(daily_tarot=dict(use_llm=True,persona='klein')))
        expected=original.compose_daily_tarot(self.cfg,self.now.replace(tzinfo=None))
        bad=Mock();bad.choices=[Mock(message=Mock(content='买入股票'))]
        for fn in (Mock(side_effect=ValueError('missing key')),Mock(return_value=bad)):
            self.assertEqual(tarot.compose(cfg,self.now,llm_fn=fn),expected)
        gate=threading.Event()
        self.addCleanup(gate.set)
        self.assertEqual(tarot.compose(cfg,self.now,timeout=.01,llm_fn=lambda *a,**k:gate.wait(.1)),expected)
        with patch.dict('sys.modules',{'deepseek_api':None}):
            self.assertEqual(tarot.compose(cfg,self.now),expected)

    def test_concurrent_claim_has_single_owner(self):
        journal.status('warmup')
        results=[]
        threads=[threading.Thread(target=lambda:results.append(journal.claim('same-day',self.now.isoformat()))) for _ in range(8)]
        for thread in threads:thread.start()
        for thread in threads:thread.join()
        self.assertEqual(results.count(True),1)

    def test_upgrade_elects_one_daily_scheduler(self):
        journal.set_daily_owner('old-runtime')
        self.assertTrue(journal.is_daily_owner('old-runtime'))
        journal.set_daily_owner('new-runtime')
        self.assertFalse(journal.is_daily_owner('old-runtime'))
        self.assertTrue(journal.is_daily_owner('new-runtime'))
        with patch('full.push_config.load',return_value=dict(channel='dingtalk')):
            sender=Mock()
            self.assertEqual(tarot.tick(self.now,config=self.cfg,sender=sender,owner_check=lambda:False),'OTHER_VERSION_OWNER')
            sender.assert_not_called()

    def test_imported_rule_and_daily_receipts_are_not_resent(self):
        from rules_lab.paths import atomic_write_json
        full=self.root/'old-full';production=self.root/'production'
        production.mkdir()
        event=dict(binding_sha='frozen',at='20261201100000',delivery='SENT')
        atomic_write_json(full/'data/board_monitor/20261201.json',dict(alerts={'original':event}))
        (production/'push_receipts_v1.jsonl').write_text(json.dumps(dict(key='dingtalk',title='今日塔罗 · 12-01',time='2026-12-01T09:00:01',ok=True,wechat_enabled=True)))
        journal.import_receipts(full,production)
        self.assertFalse(journal.claim(journal.rule_key(event,'original','delivery','2026-12-01'),'now'))
        self.assertFalse(journal.claim('daily_tarot:2026-12-01','now'))

    def test_rule_current_history_split_keeps_published_files_and_bindings(self):
        from full import webapp
        published=[dict(ref='fixture@v1',title='fixture'),dict(ref='fixture@v2',title='fixture')]
        index=dict(latest={'fixture':'v2'},drafts={})
        with patch.object(webapp,'_bootstrap_rules'),patch.object(webapp.rules,'_read_index',return_value=index), \
             patch.object(webapp.rules,'list_rules',return_value=dict(published=published)):
            app=webapp.create_app()
            response=app.test_client().get('/api/rules').json
        self.assertEqual([r['ref'] for r in response['current']],['fixture@v2'])
        self.assertEqual([r['ref'] for r in response['history']],['fixture@v1','fixture@v2'])
        self.assertEqual(len(response['published']),2)
        self.assertEqual(index,dict(latest={'fixture':'v2'},drafts={}))

    def test_import_restart_upgrade_and_existing_values_are_preserved(self):
        production=self.root/'production'
        (production/'.secrets').mkdir(parents=True)
        (production/'.secrets/deepseek.dpapi').write_bytes(b'protected-fixture')
        prod=dict(push=dict(enabled=True,provider='dingtalk',dingtalk_webhook='fixture-hook',dingtalk_secret='fixture-secret',
            daily_tarot=dict(enabled=True,time='09:15',use_llm=False,persona='klein')))
        (production/'config.yaml').write_text(yaml.safe_dump(prod))
        previous=None
        for name in ('r10','r11'):
            runtime=self.root/name
            classic=runtime/'stargazer_desktop/dist';classic.mkdir(parents=True)
            (runtime/'stagazer_r/full_edition/data').mkdir(parents=True)
            (classic/'config.yaml').write_text(yaml.safe_dump(dict(push=dict(enabled=False))))
            migrate(runtime,previous,production,new_config=True)
            full=runtime/'stagazer_r/full_edition'
            self.assertEqual((classic/'.secrets/deepseek.dpapi').read_bytes(),b'protected-fixture')
            config=yaml.safe_load((classic/'config.yaml').read_text())
            self.assertFalse(config['push']['enabled'])
            self.assertEqual(config['push']['daily_tarot']['time'],'09:15')
            push=json.loads((full/'data/push_config.json').read_bytes())
            self.assertEqual(push['dingtalk_secret'],'fixture-secret')
            if previous:
                self.assertEqual(json.loads((full/'data/trial_import.json').read_bytes()),first_marker)
            first_marker=json.loads((full/'data/trial_import.json').read_bytes())
            previous=runtime
            config['push']['daily_tarot']['time']='10:00'
            (classic/'config.yaml').write_text(yaml.safe_dump(config))
            (classic/'.secrets/deepseek.dpapi').write_bytes(b'user-edited')
            push.update(channel='none',dingtalk_webhook='user-hook')
            (full/'data/push_config.json').write_text(json.dumps(push))
            migrate(runtime,None,production)
            self.assertEqual(yaml.safe_load((classic/'config.yaml').read_text())['push']['daily_tarot']['time'],'10:00')
            self.assertEqual((classic/'.secrets/deepseek.dpapi').read_bytes(),b'user-edited')
            self.assertEqual(json.loads((full/'data/push_config.json').read_bytes())['dingtalk_webhook'],'user-hook')
            # Restore the first fixture for the next upgrade iteration.
            (classic/'.secrets/deepseek.dpapi').write_bytes(b'protected-fixture')
            push.update(channel='dingtalk',dingtalk_webhook='fixture-hook')
            (full/'data/push_config.json').write_text(json.dumps(push))
            config['push']['daily_tarot']['time']='09:15'
            (classic/'config.yaml').write_text(yaml.safe_dump(config))

    def test_rule_delivery_deduplicates_across_runtime_and_rejects_old_event(self):
        from full import board_monitor as monitor,strong_pool
        from rules_lab.paths import atomic_write_json,read_json
        at=self.now.replace(hour=10,minute=40)
        event=dict(kind='STRUCTURE_INDEX_RISK',code='SSE',at='20261201104000',binding_sha='frozen',
                   quote=dict(time='20261201104000',price=10,prev=11),delivery='PENDING',indicator_status='NOT_REQUIRED')
        sender=Mock(return_value=dict(ok=True))
        for folder in ('first','upgrade'):
            with patch.object(strong_pool,'STORE',self.root/folder),patch.object(monitor,'DELIVERY_FROM',at-timedelta(minutes=1)), \
                 patch.object(monitor,'push_config',return_value=dict(channel='dingtalk',dingtalk_webhook='fixture')), \
                 patch.object(monitor,'send_summary',sender),patch('full.strong_touch.first_card',return_value=dict(title='fixture',body='fixture')):
                atomic_write_json(monitor._file(at),dict(alerts={'same':dict(event)}))
                monitor.deliver_once(at,unified=True)
        self.assertEqual(sender.call_count,1)
        with patch.object(strong_pool,'STORE',self.root/'old'),patch.object(monitor,'DELIVERY_FROM',at), \
             patch.object(monitor,'push_config',return_value=dict(channel='dingtalk',dingtalk_webhook='fixture')),patch.object(monitor,'send_summary',sender):
            atomic_write_json(monitor._file(at),dict(alerts={'old':dict(event,at='20261201103900')}))
            self.assertFalse(monitor.deliver_once(at,unified=True))
            self.assertEqual(read_json(monitor._file(at))['alerts']['old']['delivery'],'HISTORICAL_ONLY')
        self.assertEqual(sender.call_count,1)

    def test_inside_and_farther_strong_pressure_do_not_use_weak_band(self):
        from full.structure_facts import strong_positions
        def band(lo,hi,strong):
            return dict(lower=lo,upper=hi,sources=[dict(wave=[1,2])]+([dict(wave=[3,4])] if strong else []))
        bands=[band(3651.71,3679.54,True),band(3682,3707,False),band(3800,3810,True)]
        result=strong_positions(bands,3674.49)
        self.assertEqual(result['inside'][0]['lower'],3651.71)
        self.assertEqual(result['pressure']['lower'],3800)
        self.assertEqual(strong_positions(bands[:2],3674.49)['pressure'],None)
        self.assertEqual(strong_positions(bands,3820)['inside'],[])

    def test_no_credentials_are_returned_to_ui(self):
        from full import push_config
        with patch.object(push_config,'load',return_value=dict(channel='dingtalk',dingtalk_webhook='private-hook',dingtalk_secret='private-secret',pushplus_token='private-token')):
            view=push_config.public_view()
        self.assertEqual(set(view),{'channel','dingtalk_webhook_set','dingtalk_secret_set','pushplus_token_set'})
        self.assertNotIn('private',json.dumps(view))

    def test_channel_enable_creates_fresh_trigger_boundary(self):
        from full import push_config
        with patch.object(push_config,'CFG',self.root/'push_config.json'):
            push_config.save(dict(channel='none'))
            self.assertFalse(push_config.load()['notifications_from'])
            push_config.save(dict(channel='dingtalk',dingtalk_webhook='fixture'))
            boundary=push_config.load()['notifications_from']
            self.assertIsNotNone(datetime.fromisoformat(boundary).tzinfo)
            push_config.save(push_config.load())
            self.assertEqual(push_config.load()['notifications_from'],boundary)
