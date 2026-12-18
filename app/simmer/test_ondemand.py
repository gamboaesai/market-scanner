import time
import threading
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from . import ondemand as o

class OnDemandTests(unittest.TestCase):
    def setUp(self):
        with o._lock:
            o._jobs.clear(); o._active=None; o._last_finish=0
        app=FastAPI(); app.include_router(o.router); self.client=TestClient(app)

    def test_metadata(self):
        row={'instId':'LYN-USDT','state':'live','assetClass':'Crypto','apiPermission':'reduce_only','offTime':'1797411600000'}
        result=o.instrument_info(row)
        self.assertEqual(result['scheduled_offline_at'],'2026-12-16T09:00:00+00:00')
        self.assertEqual(result['api_permission'],'reduce_only')
        self.assertIsNone(o.timestamp(''))

    def test_idle_and_invalid(self):
        self.assertEqual(self.client.get('/api/simmer/market?symbol=LYN-USDT').json()['status'],'IDLE')
        self.assertEqual(self.client.post('/api/simmer/market',json={'symbol':'../bad'}).status_code,422)

    def test_exact_instrument_gate(self):
        with patch.object(o.httpx,'Client'),patch.object(o.collector,'public',return_value=[{'instId':'OTHER-USDT'}]),patch.object(o.collector,'candles') as candles:
            self.assertEqual(o.collect_market('LYN-USDT')['status'],'NOT_LISTED')
            candles.assert_not_called()

    def test_reduce_only_metadata_preserved(self):
        row={'instId':'LYN-USDT','state':'live','apiPermission':'reduce_only','instType':'SWAP','contractType':'linear','quoteCurrency':'USDT'}
        with patch.object(o.httpx,'Client'),patch.object(o.collector,'public',return_value=[row]),patch.object(o.collector,'connect') as connect,patch.object(o.collector,'candles',return_value=[]):
            result=o.collect_market('LYN-USDT')
            self.assertEqual(result['status'],'NO_COMPLETED_CANDLES'); self.assertFalse(result['execution_eligible'])
            self.assertEqual(result['instrument']['api_permission'],'reduce_only')

    def test_single_worker_dedup_cache(self):
        gate=threading.Event(); entered=threading.Event()
        def mock(symbol):
            entered.set(); gate.wait(3)
            return o.base(symbol,'READY',result={'as_of':o.iso(time.time())})
        with patch.object(o,'collect_market',side_effect=mock) as collect:
            try:
                self.assertEqual(self.client.post('/api/simmer/market',json={'symbol':'LYN-USDT'}).json()['status'],'COLLECTING')
                self.assertTrue(entered.wait(1))
                self.assertEqual(self.client.post('/api/simmer/market',json={'symbol':'LYN-USDT'}).json()['status'],'COLLECTING')
                self.assertEqual(self.client.post('/api/simmer/market',json={'symbol':'BTC-USDT'}).json()['status'],'BUSY')
                gate.set()
                for _ in range(100):
                    r=self.client.get('/api/simmer/market?symbol=LYN-USDT').json()
                    if r['status']=='READY': break
                    time.sleep(.01)
                self.assertEqual(r['status'],'READY')
                self.assertEqual(self.client.post('/api/simmer/market',json={'symbol':'LYN-USDT'}).json()['status'],'READY')
                collect.assert_called_once()
            finally: gate.set()

    def test_stale_results(self):
        with o._lock: o._jobs['TEST-USDT']=(time.monotonic(),o.base('TEST-USDT','READY',result={'as_of':o.iso(time.time()-1000)}))
        self.assertEqual(self.client.get('/api/simmer/market?symbol=TEST-USDT').json()['status'],'STALE')

if __name__=='__main__': unittest.main(verbosity=2)
