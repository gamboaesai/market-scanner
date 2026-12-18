"""Bounded, public and unauthenticated collection. No execution imports."""
import argparse
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing
import httpx
from .engine import BAR, evaluate, valid, iso, reference, load_archive

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT/'data/simmer'
BLOFIN='https://openapi.blofin.com'
CORE=('BANK-USDT','EDEN-USDT','POWER-USDT')
SYMBOL=re.compile(r'[A-Z0-9]{1,30}-USDT')


def atomic(path, obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.tmp')
    temp.write_text(json.dumps(obj,allow_nan=False,indent=2)); temp.replace(path)


def public(client, route, params=None):
    time.sleep(.35)
    res=client.get(BLOFIN+route,params=params)
    res.raise_for_status(); body=res.json()
    if str(body.get('code'))!='0' or not isinstance(body.get('data'),list): raise ValueError('Provider response invalid')
    return body['data']


def instruments(client):
    return {r['instId'] for r in public(client,'/api/v1/market/instruments') if r.get('state')=='live' and r.get('instType')=='SWAP' and r.get('contractType')=='linear' and r.get('quoteCurrency')=='USDT' and SYMBOL.fullmatch(r.get('instId',''))}


def connect():
    DATA.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(DATA/'simmer.db',timeout=10)
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''CREATE TABLE IF NOT EXISTS candles(symbol TEXT,t INTEGER,o REAL,h REAL,l REAL,c REAL,v REAL,PRIMARY KEY(symbol,t));
    CREATE TABLE IF NOT EXISTS observations(symbol TEXT,as_of TEXT,version TEXT,payload TEXT,PRIMARY KEY(symbol,as_of,version));''')
    return db


def market_selection(live, limit):
    selected=[s for s in CORE if s in live]; ranked=[]; status='SCANNER_UNAVAILABLE'
    try:
        with closing(sqlite3.connect((ROOT/'data/market_history.db').resolve().as_uri()+'?mode=ro',uri=True,timeout=3)) as db:
            db.execute('PRAGMA query_only=ON')
            rows=db.execute('SELECT symbol,timestamp,rvol_5m FROM snapshots ORDER BY id DESC LIMIT 1500').fetchall()
        seen=set(); now=time.time()
        for s,ts,r in rows:
            if s in seen: continue
            seen.add(s)
            try:
                age=now-datetime.fromisoformat(ts.replace('Z','+00:00')).timestamp(); rv=float(r)
            except (ValueError,TypeError): continue
            if -5<=age<=900 and s in live and 0<=rv<float('inf'): ranked.append((rv,s))
        status='SCANNER_FRESH' if ranked else 'SCANNER_STALE'
    except (sqlite3.Error,OSError): pass
    selected.extend(s for _,s in sorted(ranked,reverse=True) if s not in selected)
    return selected[:limit], status


def candles(client, db, symbol, end):
    # 865 completed bars, plus current partial bar is ignored. Incremental afterwards.
    start=end-865*BAR
    existing={r[0]:r for r in db.execute('SELECT t,o,h,l,c,v FROM candles WHERE symbol=? AND t>=? AND t<? ORDER BY t',(symbol,start,end))}
    expected=set(range(start,end,BAR)); missing=expected-existing.keys()
    if missing:
        cursor=(max(missing)+BAR)*1000
        for _ in range(11):
            page=public(client,'/api/v1/market/candles',{'instId':symbol,'bar':'5m','limit':'100','after':str(cursor)})
            if not page: break
            oldest=min(int(r[0]) for r in page)
            if oldest>=cursor: raise ValueError('Candle pagination stalled')
            for r in page:
                if len(r)<9 or str(r[-1])!='1': continue
                row=(int(r[0])//1000,*(float(v) for v in r[1:6]))
                if int(r[0])%1000 or not valid(row): raise ValueError('Invalid candle')
                if start<=row[0]<end:
                    existing[row[0]]=row
            with db:
                db.executemany('INSERT OR REPLACE INTO candles VALUES (?,?,?,?,?,?,?)',[(symbol,*r) for r in existing.values()])
            missing=expected-existing.keys()
            if not missing or oldest<=start*1000: break
            cursor=min(oldest,(max(missing)+BAR)*1000)
    # Never bridge an absent most-recent bar. Return only continuous tail.
    tail=[]; t=end-BAR
    while t in existing:
        tail.append(existing[t]); t-=BAR
    return list(reversed(tail))


def refs():
    return json.loads((DATA/'references.json').read_text())


def run(limit):
    reference_data=refs(); now=int(time.time()); end=(now//BAR)*BAR
    # At candle boundary the just-closed candle may not have been confirmed yet.
    if now-end<20: end-=BAR
    result={'mode':'RESEARCH','provider':'BLOFIN','execution_eligible':False,'updated_at':iso(now),'markets':[],'errors':[],'limit':limit}
    with httpx.Client(timeout=12,follow_redirects=False) as client, closing(connect()) as db:
        live=instruments(client); symbols,source=market_selection(live,limit); result['selection']=source; result['eligible_instruments']=len(live)
        for symbol in symbols:
            try:
                rows=candles(client,db,symbol,end)
                if not rows: raise ValueError('Missing latest completed candle')
                row={'symbol':symbol,**evaluate(rows,reference_data),'covered_bars':len(rows)}
                with db: db.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?,?)',(symbol,row['as_of'],row['version'],json.dumps(row,allow_nan=False)))
                result['markets'].append(row); print(symbol,[(w['hours'],w['stage']) for w in row['windows']],flush=True)
            except (httpx.HTTPError,ValueError,TypeError,KeyError,IndexError,sqlite3.Error) as exc:
                result['errors'].append({'symbol':symbol,'error':type(exc).__name__}); print(symbol,'UNAVAILABLE',type(exc).__name__,flush=True)
                if isinstance(exc,httpx.HTTPStatusError) and exc.response.status_code==429: break
    result['attempted']=len(symbols); result['updated_at']=iso(time.time()); atomic(DATA/'watch.json',result)
    print('SIMMER',len(result['markets']),'available;',len(result['errors']),'errors',flush=True)


def replay(bank,eden):
    archives={'BANK':load_archive(bank),'EDEN':load_archive(eden)}
    peaks={'BANK':'2026-07-27T06:15:00+00:00','EDEN':'2026-12-14T22:10:00+00:00'}
    references={name:reference(rows,peaks[name]) for name,rows in archives.items()}
    atomic(DATA/'references.json',references)
    for name,rows in archives.items():
        peak=datetime.fromisoformat(peaks[name]).timestamp(); prior=[r for r in rows if r[0]+BAR<=peak]
        print(name,'pre-peak analysis',json.dumps(evaluate(prior,references),indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--limit',type=int,default=12); p.add_argument('--replay',nargs=2,metavar=('BANK_JSON','EDEN_CSV')); args=p.parse_args()
    if args.replay: replay(*args.replay)
    elif 3<=args.limit<=20: run(args.limit)
    else: p.error('limit must be 3–20')
