"""Refresh research-only DEX data for explicitly mapped live BloFin instruments."""
import json
import math
import re
import time
from urllib.parse import quote
import httpx
from .collector import DATA, ROOT, atomic, instruments
from .engine import iso

# Exact reference IDs from the previously audited CoinGecko collector.
# The match is a reference candidate, NOT independently verified exchange identity.
MAPPINGS={
    'PEPE':('pepe','PEPE-USDT'), 'POPCAT':('popcat','POPCAT-USDT'),
    'GOAT':('goatseus-maximus','GOAT-USDT'), 'BOME':('book-of-meme','BOME-USDT'),
    'BONK':('bonk','1000BONK-USDT'), 'MOG':('mog-coin','1000000MOG-USDT'),
    'WIF':('dogwifcoin','WIF-USDT'), 'BRETT':('brett','BRETT-USDT'),
}
EVM={'ethereum','base','bsc','arbitrum','polygon'}
CHAINS=EVM|{'solana','ton'}


def number(x):
    try:
        n=float(x)
        return n if math.isfinite(n) else None
    except (TypeError,ValueError,OverflowError): return None


def address(chain,x):
    return x.lower() if chain in EVM else x


def pool_record(ref,pair,now):
    chain=ref['chain']; token=ref['token_address']; base=pair.get('baseToken') or {}
    if pair.get('chainId')!=chain or address(chain,str(base.get('address','')))!=address(chain,token): return None
    pair_id=pair.get('pairAddress')
    if not isinstance(pair_id,str) or not pair_id: return None
    liq=number((pair.get('liquidity') or {}).get('usd'))
    if liq is None or liq<=0: return None
    volume=pair.get('volume') or {}; tx=(pair.get('txns') or {}).get('h1') or {}; buys=number(tx.get('buys')); sells=number(tx.get('sells')); v24=number(volume.get('h24'))
    flags=[]
    if liq<25000: flags.append('LOW_LIQUIDITY')
    if v24 is None or v24<1000: flags.append('LOW_OR_MISSING_VOLUME')
    if v24 is not None and v24/liq<.001: flags.append('LOW_TURNOVER')
    if buys is None or sells is None or buys<0 or sells<0 or buys+sells==0: flags.append('INACTIVE_OR_MISSING_TRANSACTIONS')
    return {'chain':chain,'dex':pair.get('dexId'),'token_address':token,'pair_address':pair_id,'price_usd':number(pair.get('priceUsd')),'liquidity_usd':liq,'volume_5m':number(volume.get('m5')),'volume_1h':number(volume.get('h1')),'volume_24h':v24,'buys_1h':buys,'sells_1h':sells,'change_1h_pct':number((pair.get('priceChange') or {}).get('h1')),'observed_at':iso(now),'quality_flags':flags,'reference_id':ref['coingecko_id']}


def run():
    source=json.loads((ROOT/'data/intelligence/identity_candidates.json').read_text())
    market_data={}; errors=[]; seen=set()
    with httpx.Client(timeout=15,follow_redirects=False) as client:
        live=instruments(client)
        for ref in source['references']:
            mapping=MAPPINGS.get(ref.get('symbol'))
            chain=ref.get('chain'); token=ref.get('token_address')
            if not mapping or mapping[0]!=ref.get('coingecko_id') or mapping[1] not in live or chain not in CHAINS or not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_:-]{8,120}',token): continue
            symbol=mapping[1]; key=(symbol,chain,address(chain,token))
            if key in seen: continue
            seen.add(key); item=market_data.setdefault(symbol,{'pools':[],'references':0,'errors':0}); item['references']+=1
            try:
                time.sleep(.5)
                response=client.get('https://api.dexscreener.com/token-pairs/v1/'+quote(chain,safe='')+'/'+quote(token,safe=''))
                response.raise_for_status(); pairs=response.json()
                if not isinstance(pairs,list): raise ValueError('Invalid provider response')
                now=time.time()
                for pair in pairs:
                    record=pool_record(ref,pair,now)
                    if record: item['pools'].append(record)
            except (httpx.HTTPError,ValueError,TypeError,AttributeError,KeyError) as exc:
                item['errors']+=1; errors.append({'symbol':symbol,'chain':chain,'error':type(exc).__name__})
                if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code==429:
                    errors.append({'error':'RATE_LIMITED_REMAINING_REFERENCES_SKIPPED'}); break
        for symbol,item in market_data.items():
            unique={(p['chain'],address(p['chain'],p['pair_address'])):p for p in item['pools']}
            pools=sorted(unique.values(),key=lambda p:(not p['quality_flags'],p['liquidity_usd']),reverse=True)
            item['pool_count']=len(pools); item['screen_passed']=sum(not p['quality_flags'] for p in pools); item['pools']=pools[:10]
            print(symbol,'reference pools:',item['pool_count'],'screen passed:',item['screen_passed'],flush=True)
    atomic(DATA/'dex.json',{'provider':'DEXSCREENER','mode':'RESEARCH','updated_at':iso(time.time()),'listed_markets':sorted(live),'markets':market_data,'errors':errors,'exchange_verified':False,'execution_eligible':False})
    print('DEX',len(market_data),'mapped markets;',len(errors),'errors',flush=True)


if __name__=='__main__': run()
