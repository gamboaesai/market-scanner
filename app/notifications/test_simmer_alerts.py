import unittest
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from app.notifications import monitor as m
from app.notifications import simmer_alerts as s


class SimmerAlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db=m.ledger(Path(self.tmp.name)/'ledger.db'); self.addCleanup(self.db.close); s.init(self.db)
        self.start=datetime(2026,12,16,6,0,tzinfo=timezone.utc)

    def data(self,stage,minutes=0,symbol='BASED-USDT',hours=24):
        now=self.start+timedelta(minutes=minutes)
        snap={'mode':'RESEARCH','execution_eligible':False,'provider':'BLOFIN','updated_at':now.isoformat(),'markets':[
            {'symbol':symbol,'as_of':now.isoformat(),'last_close':0.1,'covered_bars':865,
             'mode':'RESEARCH','execution_eligible':False,'version':'0.1.0',
             'windows':[{'hours':hours,'stage':stage,'impulse_pct':35,'retracement_pct':50,'recovery_pct':70}],
             'similarities':{'BANK':{'level_r':0.75,'return_r':0.03}},'rvol_24h_median':2.5}]}
        return snap,now

    def apply(self,stage,minutes=0,seed=False,symbol='BASED-USDT',hours=24):
        snap,now=self.data(stage,minutes,symbol,hours)
        return s.observe(self.db,s.rows(snap,now),self.start,seed=seed)

    def statuses(self):
        return [tuple(r) for r in self.db.execute('SELECT kind,status FROM simmer_alert_queue ORDER BY observed_at,event_key')]

    def test_seed_and_same_stage_no_alert(self):
        self.assertEqual(self.apply('SIMMER',seed=True),0)
        self.assertEqual(self.apply('SIMMER',5),0)
        self.assertEqual(self.statuses(),[])

    def test_entry_expansion_and_failure(self):
        self.apply('PULLBACK',seed=True)
        self.assertEqual(self.apply('SIMMER',5),1)
        self.assertEqual(self.apply('SIMMER',5),0)
        self.assertEqual(self.apply('EXPANSION_CANDIDATE',10),1)
        self.assertEqual(self.apply('FAILED_STRUCTURE',15),1)
        self.assertEqual(self.statuses(),[('ENTER_SIMMER','PENDING'),('EXPANSION_CANDIDATE','PENDING'),('STRUCTURE_FAILED','PENDING')])

    def test_cleared_and_repeat(self):
        self.apply('PULLBACK',seed=True)
        self.apply('SIMMER',5)
        self.assertEqual(self.apply('PULLBACK',10),1)
        self.assertEqual(self.apply('SIMMER',15),0)
        self.assertEqual(self.statuses(),[('ENTER_SIMMER','PENDING'),('SIMMER_CLEARED','PENDING')])

    def test_first_seen_and_gap(self):
        self.assertEqual(self.apply('SIMMER',5),1)
        self.assertEqual(self.apply('FAILED_STRUCTURE',30),0)
        self.assertEqual(self.apply('EXPANSION_CANDIDATE',50),0)
        self.assertEqual(self.statuses(),[('FIRST_SIMMER','PENDING')])

    def test_freshness_and_research_gate(self):
        snap,now=self.data('SIMMER')
        with self.assertRaises(ValueError): s.rows(snap,now+timedelta(minutes=20))
        snap['execution_eligible']=True
        with self.assertRaises(ValueError): s.rows(snap,now)
        snap,now=self.data('SIMMER')
        snap['markets'][0]['covered_bars']=100
        self.assertEqual(s.rows(snap,now),[])
        snap,now=self.data('SIMMER',-5)
        self.assertEqual(s.observe(self.db,s.rows(snap,now),self.start),0)

    def test_24_72_separate(self):
        self.assertEqual(self.apply('SIMMER',5,hours=24),1)
        self.assertEqual(self.apply('SIMMER',5,hours=72),1)
        self.assertEqual(len(self.statuses()),2)

    def test_dispatch_gates_dedup_and_expiry(self):
        self.apply('PULLBACK',seed=True)
        self.apply('SIMMER',5)
        now=self.start+timedelta(minutes=5)
        calls=[]
        def sender(c,p):
            calls.append(p); return True,'ok'
        self.assertEqual(s.dispatch(self.db,now,self.start,300,sender,lambda *a:a),1)
        self.assertEqual(s.dispatch(self.db,now,self.start,300,sender,lambda *a:a),0)
        self.assertEqual(self.apply('EXPANSION_CANDIDATE',6),1)
        self.assertEqual(s.dispatch(self.db,now+timedelta(minutes=1),self.start,300,sender,lambda *a:a),0)
        self.assertEqual(s.dispatch(self.db,now+timedelta(minutes=5),self.start,300,sender,lambda *a:a),1)
        self.assertEqual(len(calls),2)
        self.apply('FAILED_STRUCTURE',11)
        self.assertEqual(s.dispatch(self.db,now+timedelta(minutes=30),self.start,300,sender,lambda *a:a),0)
        self.assertEqual(self.statuses()[-1],('STRUCTURE_FAILED','EXPIRED'))

    def test_ambiguous_send_not_repeated(self):
        self.apply('SIMMER',5); now=self.start+timedelta(minutes=5)
        self.assertEqual(s.dispatch(self.db,now,self.start,0,lambda *_:(False,'unknown'),lambda *a:a),1)
        self.assertEqual(s.dispatch(self.db,now,self.start,0,lambda *_:(True,'ok'),lambda *a:a),0)
        self.assertEqual(self.statuses(),[('FIRST_SIMMER','UNCONFIRMED')])


if __name__=='__main__': unittest.main(verbosity=2)
