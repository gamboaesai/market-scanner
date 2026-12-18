import unittest
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from app.notifications import monitor as m


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.now=datetime(2026,12,16,6,0,tzinfo=timezone.utc)
        self.since=self.now-timedelta(minutes=5)
        self.stamp=self.now.isoformat()

    def test_paper_entry_and_exit(self):
        p=self.root/'paper.db'
        with closing(sqlite3.connect(p)) as db:
            db.executescript("""
                CREATE TABLE metadata(key,value);
                INSERT INTO metadata VALUES ('execution_mode','PAPER'),('execution_model','FORWARD_ORDERBOOK_PAPER');
                CREATE TABLE positions(id,symbol,strategy,direction,entry_time,entry_price,stop_loss,take_profit,status,exit_time,exit_price,exit_reason);
            """)
            for i,t in enumerate((self.stamp,(self.now-timedelta(hours=1)).isoformat())):
                db.execute('INSERT INTO positions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(i,'BANK-USDT','BANK-001','LONG',t,'0.05','0.04','0.07','CLOSED',self.stamp,'0.06','TIME_EXIT'))
            db.commit()
        events=m.paper_events(p,self.now,self.since)
        self.assertEqual(len(events),3)
        with closing(sqlite3.connect(p)) as db:
            db.execute("UPDATE metadata SET value='LIVE' WHERE key='execution_mode'")
            db.commit()
        with self.assertRaises(ValueError): m.paper_events(p,self.now,self.since)

    def test_volume_latest_only_and_threshold(self):
        p=self.root/'market.db'
        with closing(sqlite3.connect(p)) as db:
            db.execute('CREATE TABLE snapshots(id,timestamp,symbol,price,rvol_5m,rvol_15m)')
            old=(self.now-timedelta(minutes=2)).isoformat()
            for i,ts,sym,rv in [(1,old,'BANK-USDT',7),(2,self.stamp,'BANK-USDT',1),(3,self.stamp,'EDEN-USDT',4),(4,self.stamp,'POWER-USDT',3),(5,self.stamp,'BAD',9),(6,(self.now-timedelta(hours=1)).isoformat(),'PEPE-USDT',99),(7,self.stamp,'BTC-USDT','nan')]:
                db.execute('INSERT INTO snapshots VALUES(?,?,?,?,?,?)',(i,ts,sym,0.1,rv,2))
            db.commit()
        self.assertEqual([e[1] for e in m.volume_events(p,self.now,self.since)],['EDEN-USDT','POWER-USDT'])

    def test_cutoff_and_freshness(self):
        self.assertFalse(m.fresh((self.now-timedelta(minutes=6)).isoformat(),self.now,self.since))
        self.assertFalse(m.fresh('bad',self.now,self.since))
        self.assertFalse(m.fresh((self.now+timedelta(seconds=30)).isoformat(),self.now,self.since))

    def test_dedup_and_cooldown(self):
        with closing(m.ledger(self.root/'ledger.db')) as db:
            sent=[]
            def sender(c,p): sent.append(p); return True,'Delivered'
            def builder(*args): return args
            event=('volume:A:1','BANK-USDT',self.stamp,'BANK','Sample')
            self.assertEqual(m.dispatch(db,'volume-alerts',[event],self.now,300,sender,builder),1)
            self.assertEqual(m.dispatch(db,'volume-alerts',[event],self.now+timedelta(minutes=40),300,sender,builder),0)
            other=('volume:A:2','BANK-USDT',self.stamp,'BANK','Sample')
            self.assertEqual(m.dispatch(db,'volume-alerts',[other],self.now+timedelta(minutes=10),300,sender,builder),0)
            self.assertEqual(len(sent),1)

    def test_ambiguous_delivery_not_repeated(self):
        with closing(m.ledger(self.root/'ledger.db')) as db:
            e=('entry:1','BANK-USDT',self.stamp,'ENTRY','Sample')
            self.assertEqual(m.dispatch(db,'strategy-signals',[e],self.now,0,lambda *_:(False,'unknown'),lambda *a:a),1)
            self.assertEqual(m.dispatch(db,'strategy-signals',[e],self.now,0,lambda *_:(True,'ok'),lambda *a:a),0)
            self.assertEqual(db.execute('SELECT status FROM alerts').fetchone()[0],'UNCONFIRMED')


if __name__=='__main__': unittest.main(verbosity=2)
