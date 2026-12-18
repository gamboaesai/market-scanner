import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from contextlib import closing
from . import forward as f
from .engine import iso, BAR

class ForwardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.folder=Path(self.tmp.name)
        self.db=f.connect(self.folder/'forward.db')
        self.now=1800000300
        with self.db:
            self.db.execute("UPDATE metadata SET value=? WHERE key='started_at'",(iso(self.now-600),))
    def tearDown(self):
        self.db.close(); self.tmp.cleanup()
    def snapshot(self,now=None,s24='SIMMER',s72='IMPULSE',symbol='TEST-USDT'):
        now=now or self.now
        return {'updated_at':iso(now-5),'mode':'RESEARCH','execution_eligible':False,
            'markets':[{'symbol':symbol,'mode':'RESEARCH','execution_eligible':False,'as_of':iso(now-60),'last_close':100,
                       'windows':[{'hours':24,'stage':s24},{'hours':72,'stage':s72}]}]}
    def event(self):
        f.register(self.db,self.snapshot(),self.now)
        return self.db.execute('SELECT * FROM events').fetchone()
    def candles(self,start,n):
        return [(start+i*BAR,100.,125. if i in (2,3) else 105.,94. if i==1 else 98.,121. if i==3 else 102.,10.) for i in range(n)]
    def test_prospective_and_dedup(self):
        s=self.snapshot()
        self.assertEqual(f.register(self.db,s,self.now),1)
        self.assertEqual(f.register(self.db,s,self.now),0)
        e=self.db.execute('SELECT * FROM events').fetchone()
        self.assertGreater(e['start_ts'],self.now)
        self.assertEqual((e['baseline'],e['candidate24'],e['candidate72']),(1,1,0))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM outcomes').fetchone()[0],4)
    def test_pre_install_and_stale(self):
        self.assertEqual(f.register(self.db,self.snapshot(self.now-650),self.now),0)
        self.assertEqual(f.register(self.db,self.snapshot(self.now-1000),self.now),0)
    def test_refractory_and_new_candidate(self):
        self.assertEqual(f.register(self.db,self.snapshot(s24='NO_IMPULSE'),self.now),1)
        self.assertEqual(f.register(self.db,self.snapshot(self.now+600),self.now+600),1)
        self.assertEqual(f.register(self.db,self.snapshot(self.now+1200),self.now+1200),0)
        self.assertEqual(f.register(self.db,self.snapshot(self.now+86400+900),self.now+86400+900),1)
    def test_complete_future_window_and_path(self):
        e=self.event(); start=e['start_ts']
        f.save(self.db,e['symbol'],self.candles(start,12))
        finished,calls=f.evaluate_due(self.db,start+3600+31,Mock(),self.folder/'absent.db',max_requests=0)
        self.assertEqual((finished,calls),(1,0))
        r=self.db.execute('SELECT * FROM outcomes WHERE horizon_hours=1').fetchone()
        m=json.loads(r['metrics_json'])
        self.assertEqual(r['status'],'COMPLETE'); self.assertTrue(m['high_hit_20']); self.assertTrue(m['close_hit_20'])
        self.assertEqual(m['first_20up_vs_5down'],'DOWN_FIRST')
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM outcomes WHERE status='PENDING'").fetchone()[0],3)
    def test_gap_never_counts_as_miss(self):
        e=self.event(); start=e['start_ts']
        f.save(self.db,e['symbol'],self.candles(start,11))
        f.evaluate_due(self.db,start+3600+31,Mock(),self.folder/'absent.db',max_requests=0)
        r=self.db.execute('SELECT * FROM outcomes WHERE horizon_hours=1').fetchone()
        self.assertEqual(r['status'],'MISSING'); self.assertEqual(r['observed_bars'],11); self.assertIsNone(r['metrics_json'])
    def test_fetch_budget_and_confirmed_only(self):
        e=self.event(); start=e['start_ts']; end=start+3600
        raw=[[str(r[0]*1000),*map(str,r[1:]),'0','0','1'] for r in self.candles(start,12)]
        raw[0][-1]='0'
        with patch.object(f.collector,'public',return_value=raw) as public:
            finished,calls=f.evaluate_due(self.db,end+31,Mock(),self.folder/'absent.db',max_requests=1)
            self.assertEqual((finished,calls),(0,1)); public.assert_called_once()
        r=self.db.execute('SELECT * FROM outcomes WHERE horizon_hours=1').fetchone()
        self.assertEqual(r['observed_bars'],11); self.assertEqual(r['status'],'MISSING')
    def test_wick_is_not_close(self):
        r=[(0,100.,125.,94.,102.,10.)]
        m=f.metrics(r,99)
        self.assertTrue(m['high_hit_20']); self.assertFalse(m['close_hit_20']); self.assertEqual(m['first_20up_vs_5down'],'SAME_BAR_AMBIGUOUS')

if __name__=='__main__': unittest.main(verbosity=2)
