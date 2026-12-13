"""Time boundaries and persistent strategy rounds, independent of notification services."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4
from time import monotonic

from full import pullback_state as strategy
from full.structure_facts import aggregate, daily_qualification, draw, ma250, strong_positions
from full.chan_core.ownership19 import walk, interval_reader
from chan_lesson_fixtures import fixture_cases, point_series
from rules_lab.paths import TMP


class StructureTrial(unittest.TestCase):
    def test_original_lesson_segments_and_prefixes(self):
        for name, prices, ends, _ in fixture_cases():
            for sign in (1, -1):
                pens = point_series([sign*p for p in prices])
                result, journal, _ = walk(pens, interval_reader({}))
                self.assertEqual([s['end_at'] for s in result], ends, name)
                for n in range(1, len(pens)+1):
                    prefix, story, _ = walk(pens[:n], interval_reader({}))
                    self.assertEqual(story, journal[:n])
                    self.assertEqual(prefix, [s for s in result if s['confirmed_at'] <= n])

    def test_603703_right_bar_close_and_future_prefix(self):
        data = json.loads((Path(__file__).parent/'fixtures/603703_20261019.json').read_bytes())
        at35, at40 = 20261019103500, 20261019104000
        early = draw(data['bars'], at35)
        current = draw(data['bars'], at40)
        full = draw(data['bars'], 20261019113000)
        self.assertFalse(any(m['extreme_at'] == at35 for m in early['fractals']))
        mark = next(m for m in current['fractals'] if m['extreme_at'] == at35)
        self.assertEqual(mark['known_at'], at40)
        self.assertAlmostEqual(mark['price'], 9.11, places=5)
        self.assertGreater(mark['price'], 9.10)
        historical = [{k:v for k,v in m.items() if k != 'sealed_at'} for m in full['fractals'] if m['known_at'] <= at40]
        self.assertEqual(historical, [{k:v for k,v in m.items() if k != 'sealed_at'} for m in current['fractals']])

    def test_unclosed_15m_and_missing_one_minute(self):
        bars = [dict(ts=20261130000000+t, open=10, high=11, low=9, close=10) for t in (93500, 94000, 94500)]
        self.assertEqual(aggregate(bars, 15, 20261130094459), [])
        self.assertEqual(len(aggregate(bars, 15, 20261130094500)), 1)
        self.assertEqual(aggregate(bars[:1]+bars[2:], 15, 20261130094500), [])

    def test_ma250_complete_only_and_fixed_60_window(self):
        rows = [dict(date=20260000+i, open=10, high=11, low=9, close=10) for i in range(1, 251)]
        self.assertIsNone(ma250(rows, rows[-1]['date']*1000000+145959)['value'])
        self.assertEqual(ma250(rows, rows[-1]['date']*1000000+150000)['value'], 10)
        rows[-61]['low'] = 1
        facts = daily_qualification(rows, rows[-1]['date']*1000000+150000)
        self.assertEqual(facts['historical_count'], 60)
        self.assertEqual(facts['historical_low'], 9)

    def test_skip_weak_and_shared_endpoints_do_not_add_votes(self):
        weak = dict(lower=3618, upper=3618, sources=[dict(wave=[1, 2]), dict(wave=[2, 3])])
        strong = dict(lower=3584, upper=3584, sources=[dict(wave=[1, 2]), dict(wave=[3, 4])])
        out = strong_positions([weak, strong], 3630)
        self.assertEqual(out['support']['lower'], 3584)
        self.assertIsNone(out['pressure'])


class StrategyRounds(unittest.TestCase):
    def facts(self, at, *, low=9, historical=8, bottom=None, top=None, zones=None):
        return dict(code='603703', sha256=str(at), qualification=dict(low=low, low_at=20261013150000,
                    known_at=20261014150000), previous_close=10, historical_low=historical,
                    zones=zones or [dict(lower=9, upper=9.7)], bottom=bottom, top=top,
                    rule_ref='fixture@v2', rule_allowed=True)

    @staticmethod
    def bar(at, close=9.6, low=9.5):
        return dict(ts=at, open=close, high=max(close, low)+.05, low=low, close=close, complete=True)

    @staticmethod
    def mark(at, price=9.5):
        return dict(known_at=at, extreme_at=at-500, price=price, side='BOTTOM')

    def test_ab_first_wins_and_restart_dedup(self):
        at = 20261019100000
        first = self.bar(at)
        f0 = self.bar(at+500)
        top = dict(known_at=at+1000, extreme_at=at+500, price=9.8, side='TOP')
        sequence = [(first, self.facts(at)), (f0, self.facts(at+500, bottom=self.mark(at+500))),
                    (self.bar(at+1000, 9.7), self.facts(at+1000, top=top)),
                    (self.bar(at+1500, 9.6), self.facts(at+1500, top=top)),
                    (self.bar(at+2000, 9.6), self.facts(at+2000, bottom=self.mark(at+2000), top=top))]
        with patch.object(strategy, 'STORE', TMP/'structure_tests'/uuid4().hex):
            book, events = strategy.advance('603703', sequence)
            self.assertEqual([e['kind'] for e in events], ['OBSERVATION', 'BUY_POINT'])
            self.assertEqual(events[-1]['method'], 'B')
            again, repeated = strategy.advance('603703', sequence)
            self.assertEqual(repeated, [])
            self.assertEqual(book, again)
            self.assertEqual(book['state']['R']['low'], 9)

    def test_trial_outside_band_and_later_ab_suppressed(self):
        at = 20261019100000
        state, _ = strategy.step({}, self.bar(at, 9.4, 8.9), self.facts(at, historical=9))
        mark = self.mark(at+500, 8.9)
        facts = self.facts(at+500, historical=9, bottom=mark, zones=[dict(lower=9.7, upper=9.8)])
        state, events = strategy.step(state, self.bar(at+500, 9.3, 9.1), facts)
        self.assertEqual([e['kind'] for e in events], ['FIRST_TRIAL'])
        self.assertFalse(events[0]['in_band'])
        self.assertIn('不在黄金带内', events[0]['note'])
        top = dict(known_at=at+1000, extreme_at=at+500, price=9.8)
        state, _ = strategy.step(state, self.bar(at+1000, 9.7), self.facts(at+1000, top=top))
        state, later = strategy.step(state, self.bar(at+1500, 9.6), self.facts(at+1500, top=top))
        self.assertEqual(later, [])

    def test_break_invalidates_and_cannot_reuse_old_mark(self):
        at = 20261019100000
        state, _ = strategy.step({}, self.bar(at), self.facts(at))
        state, _ = strategy.step(state, self.bar(at+500), self.facts(at+500, bottom=self.mark(at+500)))
        state, events = strategy.step(state, self.bar(at+1000, 9.3, 9.2), self.facts(at+1000))
        self.assertEqual(events[0]['kind'], 'INVALIDATED')
        state, events = strategy.step(state, self.bar(at+1500), self.facts(at+1500, bottom=self.mark(at+500)))
        self.assertIsNone(state['F0'])
        self.assertEqual(events, [])

    def test_cross_day_retest_without_new_decline(self):
        at = 20261019100000
        state, _ = strategy.step({}, self.bar(at), self.facts(at))
        state, _ = strategy.step(state, self.bar(at+500), self.facts(at+500, bottom=self.mark(at+500)))
        root = state['R'].copy()
        next_day = 20261020093500
        top = dict(known_at=next_day, extreme_at=next_day-500, price=9.9)
        state, _ = strategy.step(state, self.bar(next_day,9.8), self.facts(next_day,top=top))
        state, events = strategy.step(state, self.bar(next_day+500,9.7), self.facts(next_day+500,top=top))
        self.assertEqual(events[0]['kind'], 'BUY_POINT')
        self.assertEqual(state['R'], root)

    def test_gap_discards_previous_f0(self):
        at = 20261019100000
        state, _ = strategy.step({}, self.bar(at), self.facts(at))
        state, _ = strategy.step(state, self.bar(at+500), self.facts(at+500, bottom=self.mark(at+500)))
        facts = dict(self.facts(at+2000), gap_before=at+2000)
        state, events = strategy.step(state, self.bar(at+2000,9.8), facts)
        self.assertEqual(events[0]['reason'], 'MINUTE_GAP')
        self.assertIsNone(state['F0'])

    def test_a_can_arrive_before_b_without_an_extra_sealing_bar(self):
        at=20261019100000
        state,_=strategy.step({},self.bar(at),self.facts(at))
        state,_=strategy.step(state,self.bar(at+500),self.facts(at+500,bottom=self.mark(at+500)))
        top=dict(known_at=at+1000,extreme_at=at+500,price=9.8)
        state,_=strategy.step(state,self.bar(at+1000,9.7),self.facts(at+1000,top=top))
        state,_=strategy.step(state,self.bar(at+1500,9.6),dict(self.facts(at+1500,top=top),rule_allowed=False))
        state,events=strategy.step(state,self.bar(at+2000,9.65),self.facts(at+2000,top=top,bottom=self.mark(at+2000,9.55)))
        self.assertEqual(events[0]['method'],'A')
        self.assertEqual(events[0]['at'],at+2000)


class ExplanationContract(unittest.TestCase):
    def test_timeout_returns_immediately_and_cannot_change_facts(self):
        from full import structure_explainer as ai
        from threading import Event
        snapshot = dict(sha256=uuid4().hex, price=9.11, map={}, periods={}, ma250={})
        wait = Event()
        def delayed(payload, timeout):
            wait.wait(.2)
            return {'evidence_ids':['price']}
        start = monotonic()
        job = ai.request(snapshot, enabled=True, provider=delayed, timeout=.01)
        self.assertLess(monotonic()-start, .1)
        with patch.object(ai, 'monotonic', return_value=monotonic()+1):
            result = ai.public(job['id'])
        wait.set()
        self.assertEqual(result['status'], 'TIMEOUT_FACTS_FALLBACK')
        self.assertIn('9.1100', result['text'])
        self.assertEqual(snapshot['price'], 9.11)

    def test_model_invented_values_are_never_displayed(self):
        from full import structure_explainer as ai
        snapshot = dict(sha256=uuid4().hex, price=9.11, map={}, periods={}, ma250={})
        def invalid(payload, timeout):
            return {'evidence_ids':['invented_price_999'], 'text':'999，允许买入，胜率99%'}
        job = ai.request(snapshot, enabled=True, provider=invalid)
        from time import sleep
        for _ in range(20):
            result = ai.public(job['id'])
            if result['status']!='PENDING':
                break
            sleep(.005)
        self.assertEqual(result['status'], 'FACTS_FALLBACK')
        self.assertNotIn('999', result['text'])


class IntegrationBoundaries(unittest.TestCase):
    def test_named_draft_delete_does_not_remove_published_binding(self):
        from full import webapp
        from rules_lab import rules
        from rules_lab.paths import atomic_write_json
        original=rules.get('lvp_golden')
        target=TMP/'draft_api_tests'/uuid4().hex
        with patch.dict('os.environ',{'RULES_LAB_RULE_ROOT':str(target)}),patch.object(webapp,'_bootstrap_rules'):
            client=webapp.create_app().test_client()
            saved=client.post('/api/rule/draft',json=dict(rule=original,name='结构验收临时草稿'))
            self.assertTrue(saved.json['ok'],saved.json)
            rid=saved.json['rule_id']
            published=client.post('/api/rule/publish',json=dict(rule_id=rid))
            self.assertTrue(published.json['ok'],published.json)
            ref=published.json['ref']
            before=rules.get(ref)
            saved=client.post('/api/rule/draft',json=dict(rule=before,name='结构验收临时草稿',source_ref=ref))
            self.assertEqual(saved.json['rule_id'],rid)
            self.assertTrue(client.post('/api/rule/draft/delete',json=dict(rule_id=rid)).json['ok'])
            self.assertNotIn(rid,rules._read_index()['drafts'])
            self.assertEqual(rules.get(ref),before)

    def test_structural_monitor_restart_keeps_replay_result_contract(self):
        from full.structure_replay import run_monitor
        from rules_lab.state_store import RunContext,LocalInbox,EventStore
        from unittest.mock import Mock
        run=RunContext('structure_contract_'+uuid4().hex)
        snap=Mock()
        snap.snapshot_ref.return_value={'fixture':True}
        frozen=dict(day=20261019,observation_day=20261016,rule_ref='fixture@v2',candidates=[])
        inbox=LocalInbox(run)
        for restarted in (False,True):
            result=run_monitor(snap,{},frozen,run,inbox,EventStore(run,20261019),restart=restarted)
            self.assertEqual(result['counts']['duplicate_trigger_bars'],0)
            self.assertEqual(result['resent'],[])
            self.assertEqual(result['recovery']['terminal'],0)

    def test_durable_outbox_recovers_between_state_and_queue_commit(self):
        from full import board_monitor as monitor, strong_pool, unified_live
        from full import structure_runtime
        from rules_lab.paths import atomic_write_json,read_json
        from datetime import datetime
        now=datetime(2026,11,26,10,40,tzinfo=strong_pool.ZONE)
        at=20261126104000
        target=TMP/'outbox_tests'/uuid4().hex
        item=dict(id='event',code='603703',kind='FIRST_TRIAL',at=at,delivery='QUEUED')
        book=dict(state=dict(status='FIRST_TRIAL_REPORTED'),events={'event':item},facts={})
        row=dict(code='603703',name='样本',alert_source='观察名单',rule_binding=dict(
            structure_version='STRUCTURE_20261130_V1',zones=[dict(lower=9,upper=9.7)],boards=[],rule_ref='fixture@v2'))
        quote=dict(time=str(at),price=9.6,prev=10)
        with patch.object(strong_pool,'STORE',target/'monitor'),patch.object(strategy,'STORE',target/'strategy'), \
             patch.object(unified_live,'live_targets',return_value={'603703':row}), \
             patch('full.vipdoc_reader.calendar_days',return_value=[20261126]), \
             patch.object(structure_runtime,'signal_facts',return_value=(dict(minute_bars=[dict(ts=at)]),(book,[]))), \
             patch.object(monitor,'push_config',return_value=dict(channel='none')):
            atomic_write_json(strategy.STORE/'603703.json',book)
            monitor.unified_tick(now,lambda codes:{'603703':quote})
            self.assertIn('event',read_json(monitor._file(now))['alerts'])
            self.assertFalse(monitor.deliver_once(now,unified=True))
            self.assertEqual(read_json(strategy.STORE/'603703.json')['events']['event']['delivery'],'LOCAL_ONLY')

    def test_live_and_replay_share_tape_and_future_bars_cannot_rewrite_events(self):
        from full.structure_runtime import strategy_tape, signal_facts
        from rules_lab import rules
        data = json.loads((Path(__file__).parent/'fixtures/603703_20261019.json').read_bytes())
        data['bars'] = [dict(b, volume=b['raw_volume']) for b in data['bars']]
        rule = rules.get('lvp_golden')
        rule['trigger'] = dict(op='AND',children=[dict(field='quote_fresh',op='==',value=1),
                                                 dict(field='price_in_zone',op='==',value=1)])
        row = dict(code='603703', rule_binding=dict(day=20261019, available_at='2026-10-18T16:00:00+08:00',
            rule_ref='fixture@v2',rule=rule,zones=[dict(lower=9,upper=9.7)],atr_ref=.2,float_mv=None))
        def view(cutoff):
            return dict(cutoff=cutoff,minute_bars=[b for b in data['bars'] if b['ts']<=cutoff],
                structure=draw(data['bars'],cutoff),market='SSE',periods={'1':dict(status='MISSING')},
                map=dict(previous_close=10,sha256='frozen',daily=dict(historical_low=8,
                    qualification=dict(low=9.1,low_at=20261013150000,known_at=20261014150000))))
        early = view(20261019104000)
        later = view(20261019113000)
        def replay(v):
            state, emitted = {}, []
            for bar,facts in strategy_tape(row,v):
                state, events = strategy.step(state,bar,facts)
                emitted.extend(events)
            return emitted
        expected = replay(early)
        self.assertEqual(expected,[e for e in replay(later) if e['at']<=early['cutoff']])
        with patch.object(strategy,'STORE',TMP/'shared_tape'/uuid4().hex):
            _, (_, emitted) = signal_facts(row,dict(time=str(early['cutoff'])),None,
                                           snapshot_reader=lambda *args,**kw:early)
        self.assertEqual([e['id'] for e in expected],[e['id'] for e in emitted])

    def test_rule_migration_is_versioned_idempotent_and_keeps_user_draft(self):
        from full import unified_live, webapp
        from rules_lab import rules
        from rules_lab.paths import atomic_write_json
        target = TMP/'structure_rules'/uuid4().hex
        original = rules.prepare(rules.get('lvp_golden'), version='v1', status='PUBLISHED')
        with patch.dict('os.environ', {'RULES_LAB_RULE_ROOT':str(target)}), patch.object(webapp, '_ACTIVE_RULE', target/'active.json'):
            original['rule_id'] = unified_live.RULE_ID
            original['sha256'] = rules.content_sha(original)
            path = rules._published()/(unified_live.RULE_ID+'@v1.json')
            atomic_write_json(path, original)
            draft = rules._write_draft(rules.prepare(original))
            atomic_write_json(webapp._ACTIVE_RULE, {'ref':unified_live.RULE_ID+'@v1'})
            rules._write_index(dict(latest={unified_live.RULE_ID:'v1'}, drafts={unified_live.RULE_ID:str(draft.relative_to(rules.ROOT))}))
            before = path.read_bytes(), draft.read_bytes()
            unified_live.install_structure_revision()
            unified_live.install_structure_revision()
            self.assertEqual(path.read_bytes(), before[0])
            self.assertEqual(draft.read_bytes(), before[1])
            self.assertIn(unified_live.RULE_ID, rules._read_index()['drafts'])
            new = rules.get(unified_live.RULE_ID+'@v2')
            self.assertEqual(new['events']['structure_version'], 'STRUCTURE_20261130_V1')
            self.assertEqual(rules.content_sha(new), new['sha256'])

    def test_api_and_explanation_share_facts_and_paid_calls_are_rejected(self):
        from flask import Flask
        from full import structure_runtime as runtime
        from full.structure_explainer import statements
        app = Flask(__name__)
        runtime.install_routes(app)
        facts = dict(sha256='fixture', price=9.11, data_through=20261019104000, map={}, positions={}, ma250={})
        with patch.object(runtime, 'snapshot', return_value=facts) as reader:
            client = app.test_client()
            response = client.get('/api/structure/snapshot?code=603703&cutoff=20261019104000')
            self.assertEqual(response.json['snapshot'], facts)
            self.assertIn('9.1100', statements(response.json['snapshot'])['price'])
            self.assertEqual(client.post('/api/structure/explain',json=dict(code='603703',paid_api=True)).status_code,409)
            self.assertEqual(reader.call_count,1)

    def test_index_risk_waits_for_completed_fractal_and_strong_pressure(self):
        from full.index_structure_monitor import risk_events
        at = 20261130100000
        view = dict(cutoff=at, code='SSE', sha256='facts', price=3630,
            map=dict(sha256='frozen', previous_close=3650),
            positions=dict(bands=[dict(lower=3640,upper=3645,independent_groups=2)]),
            structure=dict(fractals=[dict(side='TOP',price=3642,extreme_at=at-500,known_at=at+500)]),
            periods={'15':dict(fractals=[])})
        self.assertEqual(risk_events(view),[])
        view['cutoff']=at+500
        self.assertEqual(risk_events(view)[0]['at'],str(at+500))


if __name__ == '__main__':
    unittest.main()
