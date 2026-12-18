"""Offline regression tests for the research engine, identity and cache gates."""
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from datetime import datetime, timezone
from .engine import BAR, structure, evaluate, reference, iso, continuous
from . import api, collector, dex
from fastapi import FastAPI
from fastapi.testclient import TestClient


def sample(n=865):
    # Rising price with a down-up segment, fixed valid candle series.
    return [(i*BAR,100+i*.02,101+i*.02,99+i*.02,100+i*.02,10.0) for i in range(n)]


class TestSimmer(unittest.TestCase):
    def test_frozen_shape(self):
        prices=[100.0]*144+[150.0]*120+[125.0]*12+[140.0]*12
        rows=[(i*BAR,c,c+1,c-1,c,10.0) for i,c in enumerate(prices)]
        x=structure(rows,24)
        self.assertEqual(x['stage'],'SIMMER'); self.assertEqual(x['impulse_pct'],50); self.assertEqual(x['retracement_pct'],50); self.assertEqual(x['recovery_pct'],60)
        # A deep failed structure stays separate, and no gap is imputed.
        rows[-12]=(rows[-12][0],90,91,89,90,10)
        self.assertEqual(structure(rows,24)['stage'],'FAILED_STRUCTURE')
        self.assertEqual(structure(rows[:100]+rows[101:],24)['stage'],'INSUFFICIENT_DATA')

    def test_reference_and_wick(self):
        rows=sample(); anchor=rows[-1][0]+BAR
        ref=reference(rows,iso(anchor)); result=evaluate(rows,{'TEST':ref})
        self.assertAlmostEqual(result['similarities']['TEST']['level_r'],1)
        self.assertFalse(result['extreme_rejection'])
        rows.append((anchor,120,200,119,121,500))
        self.assertTrue(evaluate(rows,{'TEST':ref})['extreme_rejection'])
        self.assertFalse(evaluate(rows,{'TEST':ref})['execution_eligible'])
        self.assertEqual(reference(rows,iso(anchor)),ref)

    def test_pool_address_gate(self):
        ref={'chain':'solana','token_address':'AbCd12345678','coingecko_id':'test'}
        pair={'chainId':'solana','baseToken':{'address':'abcd12345678'},'pairAddress':'pair','liquidity':{'usd':25000},'volume':{'h24':10000},'txns':{'h1':{'buys':4,'sells':5}}}
        self.assertIsNone(dex.pool_record(ref,pair,1000))
        pair['baseToken']['address']=ref['token_address']
        p=dex.pool_record(ref,pair,1000); self.assertEqual(p['quality_flags'],[])
        pair['txns']['h1']['buys']=0; pair['txns']['h1']['sells']=0
        self.assertTrue(dex.pool_record(ref,pair,1000)['quality_flags'])

    def test_candle_pagination_and_cache(self):
        rows=sample(); end=rows[-1][0]+BAR
        class Mock:
            def __init__(self): self.calls=0
            def get(self,*args,**kw):
                self.calls+=1; cursor=int(kw['params']['after'])
                page=[r for r in rows if r[0]*1000<cursor][-100:][::-1]
                data=[[str(r[0]*1000),*map(str,r[1:]),'0','0','1'] for r in page]
                return type('Response',(),{'raise_for_status':lambda self:None,'json':lambda self:{'code':'0','data':data}})()
        with tempfile.TemporaryDirectory() as folder, patch.object(collector,'DATA',Path(folder)),patch.object(collector.time,'sleep'):
            db=collector.connect()
            try:
                client=Mock(); self.assertEqual(collector.candles(client,db,'TEST-USDT',end),rows)
                calls=client.calls; self.assertEqual(collector.candles(client,db,'TEST-USDT',end),rows); self.assertEqual(calls,client.calls)
            finally: db.close()

    def test_api_missing_stale_and_valid(self):
        app=FastAPI(); app.include_router(api.router)
        with tempfile.TemporaryDirectory() as folder,patch.object(api,'DATA',Path(folder)):
            client=TestClient(app)
            self.assertEqual(client.get('/api/simmer/watch').json()['status'],'WAITING')
            self.assertEqual(client.get('/api/simmer/dex',params={'symbol':'../invalid'}).status_code,422)
            now=datetime.now(timezone.utc).timestamp()
            collector.atomic(Path(folder)/'dex.json',{'updated_at':iso(now-400),'listed_markets':['PEPE-USDT'],'markets':{},'errors':[]})
            self.assertEqual(client.get('/api/simmer/dex?symbol=PEPE-USDT').json()['status'],'STALE')
            collector.atomic(Path(folder)/'dex.json',{'updated_at':iso(now),'listed_markets':['PEPE-USDT'],'markets':{},'errors':[]})
            self.assertEqual(client.get('/api/simmer/dex?symbol=PEPE-USDT').json()['status'],'NO_REFERENCE')
            self.assertEqual(client.get('/api/simmer/dex?symbol=OTHER-USDT').json()['status'],'NOT_LISTED')


if __name__=='__main__': unittest.main(verbosity=2)
