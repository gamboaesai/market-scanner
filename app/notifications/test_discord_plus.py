import json
import sqlite3
import struct
import sys
import tempfile
import unittest
from datetime import datetime,timezone,timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType,SimpleNamespace
from unittest.mock import patch
from app.notifications import chart_alerts as c, daily_recap as d, monitor as m

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.now=datetime(2026,12,16,6,tzinfo=timezone.utc)
        self.start,self.end=d.period(self.now)

    def chart_db(self):
        path=self.root/'simmer.db'
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE candles(symbol,t,o,h,l,c,v)')
            end=int(self.now.timestamp())
            db.executemany('INSERT INTO candles VALUES(?,?,?,?,?,?,?)',[
                ('BANK-USDT',end-24*3600+i*300,100+i*.01,102+i*.01,99+i*.01,101+i*.01,1000+i)
                for i in range(288)
            ]+[('BANK-USDT',end,999,1000,998,999,999)])
        return path

    def test_chart_exact_cutoff_and_decode(self):
        path=self.chart_db()
        rows=c.get_candles('BANK-USDT',24,self.now.isoformat(),path)
        self.assertEqual(len(rows),288)
        self.assertEqual(rows[-1][0],int(self.now.timestamp())-300)
        self.assertLess(rows[-1][4],999)
        png=c.render('BANK-USDT',24,self.now.isoformat(),'ENTER_SIMMER',rows)
        self.assertEqual(png[:8],b'\x89PNG\r\n\x1a\n')
        self.assertEqual(struct.unpack('>II',png[16:24]),(c.WIDTH,c.HEIGHT))
        with sqlite3.connect(path) as db: db.execute('DELETE FROM candles WHERE t=?',(rows[100][0],))
        with self.assertRaises(ValueError): c.get_candles('BANK-USDT',24,self.now.isoformat(),path)

    def test_attachment_and_no_ambiguous_retry(self):
        path=self.chart_db()
        row={'symbol':'BANK-USDT','hours':24,'observed_at':self.now.isoformat(),'kind':'ENTER_SIMMER'}
        stub=ModuleType('app.notifications.discord')
        stub.load_webhook=lambda _: 'https://discord.com/api/webhooks/1/mock'
        calls=[]
        stub.send_notification=lambda *a: calls.append('text') or (True,'ok')
        def post(url,**kw):
            calls.append(kw)
            return SimpleNamespace(status_code=429)
        with patch.dict(sys.modules,{'app.notifications.discord':stub}):
            ok,_=c.send_with_charts('market-radar',{'embeds':[{'title':'test'}]},[row],path=path,post=post)
            self.assertFalse(ok)
            self.assertEqual(len(calls),1)
            self.assertEqual(json.loads(calls[0]['data']['payload_json'])['embeds'][0]['image']['url'],'attachment://BANK-USDT-24H-1.png')
            self.assertEqual(calls[0]['files'][0][0],'files[0]')
            self.assertEqual(calls[0]['files'][0][1][2],'image/png')
            bad={**row,'hours':72}
            self.assertTrue(c.send_with_charts('market-radar',{'embeds':[]},[bad],path=path,post=post)[0])
            self.assertEqual(calls[-1],'text')

    def paper_db(self,model=d.MODEL_LONG):
        path=self.root/('long.db' if model==d.MODEL_LONG else 'short.db')
        created=(self.start-timedelta(days=2)).isoformat()
        direction='LONG' if model==d.MODEL_LONG else 'SHORT'
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE metadata(key,value)')
            db.executemany('INSERT INTO metadata VALUES(?,?)',[('execution_mode','PAPER'),('execution_model',model),('created_at',created),('initial_capital','100')])
            db.execute('CREATE TABLE account(id,initial_capital,created_at)')
            db.execute('INSERT INTO account VALUES(1,?,?)',('100',created))
            db.execute('CREATE TABLE positions(id,strategy,direction,status,entry_time,exit_time,realized_pnl,entry_fee,exit_fee)')
            def row(i,entry,exit,pnl,status='CLOSED'):
                return (i,'BANK-001',direction,status,entry.isoformat(),exit.isoformat() if exit else None,pnl,'0.1','0.2' if exit else None)
            db.executemany('INSERT INTO positions VALUES(?,?,?,?,?,?,?,?,?)',[
                row(1,self.start-timedelta(hours=3),self.start-timedelta(hours=2),'5'),
                row(2,self.start-timedelta(hours=1),self.start,'2'),
                row(3,self.start+timedelta(hours=1),self.start+timedelta(hours=2),'-1'),
                row(4,self.start+timedelta(hours=3),self.end,'99'),
                row(5,self.start+timedelta(hours=4),None,None,'OPEN'),
                row(6,self.end,None,None,'OPEN'),
            ])
        return path

    def test_utc_closed_trades_and_fees(self):
        path=self.paper_db()
        result=d.summarize(path,d.MODEL_LONG,self.start,self.end)
        self.assertEqual(result['closed'],2)
        self.assertEqual(result['entries'],3)
        self.assertEqual(result['open_at_end'],2)
        self.assertEqual(result['net_pnl'],Decimal('1'))
        self.assertEqual(result['fees'],Decimal('0.6'))
        self.assertEqual(result['win_rate'],Decimal('50'))
        self.assertEqual(result['profit_factor'],Decimal('2'))
        self.assertEqual(result['cumulative_return'],Decimal('6'))
        self.assertAlmostEqual(float(result['drawdown']),100/107)
        day,payload=d.make_payload(self.now,path,self.root/'absent.db')
        self.assertEqual(day,'2026-12-15')
        self.assertIn('not initialized',payload['embeds'][0]['fields'][1]['value'])
        self.assertIn('Not live returns',payload['embeds'][0]['description'])

    def test_short_separate_and_identity(self):
        long=self.paper_db(); short=self.paper_db(d.MODEL_SHORT)
        _,payload=d.make_payload(self.now,long,short)
        self.assertIn('SHORT PAPER PILOT',payload['embeds'][0]['fields'][1]['name'])
        self.assertIn('+1.0000 USDT',payload['embeds'][0]['fields'][1]['value'])
        with self.assertRaises(ValueError): d.summarize(short,d.MODEL_LONG,self.start,self.end)

    def test_daily_gate_and_dedup(self):
        db=m.ledger(self.root/'ledger.db')
        self.addCleanup(db.close); d.initialize(db)
        calls=[]
        sender=lambda p: calls.append(p) or False
        self.assertEqual(d.publish(db,'2026-12-15',{},self.now,sender),'DISABLED')
        with db: db.execute('UPDATE daily_recap_control SET enabled=1')
        self.assertEqual(d.publish(db,'2026-12-15',{},self.now,sender),'UNCONFIRMED')
        self.assertEqual(d.publish(db,'2026-12-15',{},self.now,sender),'ALREADY_ATTEMPTED')
        self.assertEqual(len(calls),1)

    def test_dispatch_uses_chart_sender_once(self):
        from app.notifications import simmer_alerts as s
        db=m.ledger(self.root/'queue.db')
        self.addCleanup(db.close); s.init(db)
        stamp=self.now.isoformat()
        with db:
            db.execute("INSERT INTO simmer_alert_queue VALUES(?,?,?,?,?,?,?,'PENDING',NULL)",
                       ('event','BANK-USDT',24,'ENTER_SIMMER',stamp,'Test','Body'))
        calls=[]
        def chart_sender(channel,payload,batch):
            calls.append((channel,len(batch))); return False,'unconfirmed'
        def plain(*args):
            self.fail('Plain sender should not be invoked')
        for expected in (1,0):
            self.assertEqual(s.dispatch(db,self.now,self.now-timedelta(minutes=1),0,plain,lambda *a:{},chart_sender=chart_sender),expected)
        self.assertEqual(calls,[('market-radar',1)])
        self.assertEqual(db.execute('SELECT status FROM simmer_alert_queue').fetchone()[0],'UNCONFIRMED')

    def test_performance_secret_permissions(self):
        file=self.root/'test.secret'
        file.write_text('https://discord.com/api/webhooks/123/mock-token')
        file.chmod(0o644)
        with self.assertRaises(ValueError): d.webhook(file)
        file.chmod(0o600)
        self.assertTrue(d.webhook(file).endswith('mock-token'))

if __name__=='__main__': unittest.main(verbosity=2)
