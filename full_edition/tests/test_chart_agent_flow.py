from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import unittest

from full.trial_agent import authorizes
from full import chart_annotations
from rules_lab.paths import ROOT


class ChartAgentFlow(unittest.TestCase):
    def test_plan_questions_and_negation_do_not_authorize_writes(self):
        for message in ['能否把001330加入计划','不要把001330加入计划','是否加入计划？','001330适合加入计划吗']:
            self.assertFalse(authorizes(message,'prepare_golden_plan'))
        self.assertTrue(authorizes('请把001330加入明天的计划','prepare_golden_plan'))

    def test_research_read_does_not_authorize_proposal(self):
        self.assertFalse(authorizes('解释一下因子IC','research_proposal'))
        self.assertFalse(authorizes('是否需要调整规则','research_proposal'))
        self.assertTrue(authorizes('请结合因子研究推荐规则调整建议','research_proposal'))

    def test_watch_and_trade_writes_require_explicit_intent(self):
        self.assertTrue(authorizes('请将001330加入观察名单','wl_add_watch'))
        self.assertFalse(authorizes('不要加入观察名单','wl_add_watch'))
        self.assertTrue(authorizes('我买入了001330，价格5.4','record_trade'))
        self.assertFalse(authorizes('001330能买入吗','record_trade'))

    def test_new_drawing_tools_and_styles_round_trip(self):
        folder=ROOT/'_tmp/chart_agent'/uuid4().hex
        key=dict(workspace='测试:详细结构',code='002275',period='5m')
        anchors=[dict(ts=20261202100000,price=12),dict(ts=20261202100500,price=13),dict(ts=20261202101000,price=12.5)]
        drawings=[dict(id='arrow',kind='arrow',color='#e7a16a',width=3,dash='dashed',points=anchors[:2]),
                  dict(id='channel',kind='channel',color='#e7a16a',width=1,dash='solid',points=anchors)]
        with patch.object(chart_annotations,'STATE',folder):
            saved=chart_annotations.save(key,drawings,0)
            self.assertEqual(chart_annotations.read(key),saved)
            invalid=deepcopy(drawings);invalid[1]['points']=anchors[:2]
            with self.assertRaises(ValueError):chart_annotations.save(key,invalid,1)
            invalid=deepcopy(drawings);invalid[0]['width']=10
            with self.assertRaises(ValueError):chart_annotations.save(key,invalid,1)
            self.assertEqual(chart_annotations.read(key)['revision'],1)


if __name__=='__main__':unittest.main()
