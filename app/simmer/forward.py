"""Prospective SIMMER event study. Isolated from the paper execution engine."""
import argparse
import json
import math
import sqlite3
import time
from contextlib import closing
from pathlib import Path
import httpx
from . import collector
from .engine import BAR, iso, parse_ts, valid

ROOT=collector.ROOT
DATA=ROOT/'data/simmer'
DB=DATA/'forward.db'
SOURCE=DATA/'simmer.db'
WATCH=DATA/'watch.json'
HORIZONS=(1,4,12,24)
COOLDOWN=24*3600
TARGETS=(10,20,50)
MAX_REQUESTS=8
VERSION='forward-v0.3.0'
SCHEMA="""
CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, symbol TEXT NOT NULL, observation_at TEXT NOT NULL,
 registered_ts INTEGER NOT NULL, start_ts INTEGER NOT NULL,
 watch_updated_at TEXT NOT NULL, anchor_close REAL NOT NULL,
 stage24 TEXT NOT NULL, stage72 TEXT NOT NULL,
 baseline INTEGER NOT NULL, candidate24 INTEGER NOT NULL, candidate72 INTEGER NOT NULL,
 rules_version TEXT NOT NULL, feature_json TEXT NOT NULL,
 UNIQUE(symbol,observation_at,rules_version)
);
CREATE INDEX IF NOT EXISTS event_symbol ON events(symbol,registered_ts);
CREATE TABLE IF NOT EXISTS outcomes(
 event_id INTEGER NOT NULL REFERENCES events(id), horizon_hours INTEGER NOT NULL,
 end_ts INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'PENDING',
 attempts INTEGER NOT NULL DEFAULT 0, next_retry INTEGER NOT NULL DEFAULT 0,
 expected_bars INTEGER NOT NULL, observed_bars INTEGER NOT NULL DEFAULT 0,
 evaluated_at TEXT, metrics_json TEXT, error TEXT,
 PRIMARY KEY(event_id,horizon_hours)
);
CREATE INDEX IF NOT EXISTS outcome_due ON outcomes(status,end_ts,next_retry);
CREATE TABLE IF NOT EXISTS outcome_candles(
 symbol TEXT NOT NULL,t INTEGER NOT NULL,o REAL NOT NULL,h REAL NOT NULL,l REAL NOT NULL,
 c REAL NOT NULL,v REAL NOT NULL, PRIMARY KEY(symbol,t)
);
"""

def connect(path=DB):
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=15)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript(SCHEMA)
    with db:
        db.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)',('started_at',iso(time.time())))
        db.execute('INSERT OR IGNORE INTO metadata VALUES (?,?)',('rules_version',VERSION))
    return db

def read_only(path):
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA query_only=ON')
    return db

def register(db,snapshot,now):
    """Only the latest automatic watch snapshot, registered strictly after deployment."""
    started=parse_ts(db.execute("SELECT value FROM metadata WHERE key='started_at'").fetchone()[0])
    updated=parse_ts(snapshot['updated_at'])
    if snapshot.get('mode')!='RESEARCH' or snapshot.get('execution_eligible') is not False:
        raise ValueError('Unexpected watch snapshot')
    if updated<started or not -5<=now-updated<=900:
        return 0
    inserted=0
    for item in snapshot['markets']:
        try:
            symbol=item['symbol']; anchor=parse_ts(item['as_of']); ref=float(item['last_close'])
            if not collector.SYMBOL.fullmatch(symbol) or not math.isfinite(ref) or ref<=0:
                continue
            if item.get('execution_eligible') is not False or item.get('mode')!='RESEARCH':
                continue
            if anchor>updated+5 or not -5<=now-anchor<=900:
                continue
            windows={w['hours']:w['stage'] for w in item['windows']}
            s24=windows.get(24,'INSUFFICIENT_DATA'); s72=windows.get(72,'INSUFFICIENT_DATA')
            if s24=='INSUFFICIENT_DATA': continue
        except (KeyError,TypeError,ValueError,OverflowError):
            continue
        # A market may qualify for both cohorts; identical event/outcomes stored once.
        # Classification is frozen as observed, with separate refractory periods.
        with db:
            if db.execute('SELECT 1 FROM events WHERE symbol=? AND observation_at=? AND rules_version=?',(symbol,item['as_of'],VERSION)).fetchone(): continue
            previous=db.execute('''SELECT MAX(CASE WHEN baseline=1 THEN registered_ts END),
                MAX(CASE WHEN candidate24=1 THEN registered_ts END),
                MAX(CASE WHEN candidate72=1 THEN registered_ts END)
                FROM events WHERE symbol=?''',(symbol,)).fetchone()
            available=lambda last: last is None or now-last>=COOLDOWN
            baseline=available(previous[0])
            c24=s24=='SIMMER' and available(previous[1])
            c72=s72=='SIMMER' and available(previous[2])
            if not (baseline or c24 or c72): continue
            # Start strictly after registration; first FUTURE candle open is the
            # outcome reference, not a simulated fill. Preserve detection close.
            start=(now//BAR+1)*BAR
            cursor=db.execute('''INSERT INTO events(symbol,observation_at,registered_ts,start_ts,watch_updated_at,anchor_close,
                stage24,stage72,baseline,candidate24,candidate72,rules_version,feature_json)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',(symbol,item['as_of'],now,start,snapshot['updated_at'],ref,s24,s72,int(baseline),int(c24),int(c72),VERSION,json.dumps(item,allow_nan=False)))
            db.executemany('INSERT INTO outcomes(event_id,horizon_hours,end_ts,expected_bars) VALUES (?,?,?,?)',
                [(cursor.lastrowid,h,start+h*3600,h*12) for h in HORIZONS])
            inserted+=1
            print('REGISTER',symbol,'24h',s24,'72h',s72,'baseline',int(baseline),'candidate',int(c24 or c72),'start',iso(start),flush=True)
    return inserted

def row_tuple(row):
    return tuple(row[k] for k in ('t','o','h','l','c','v'))

def copy_source(db,symbol,start,end,source):
    if not source.exists(): return
    try:
        with closing(read_only(source)) as cache:
            rows=[row_tuple(r) for r in cache.execute('SELECT t,o,h,l,c,v FROM candles WHERE symbol=? AND t>=? AND t<? ORDER BY t',(symbol,start,end))]
        save(db,symbol,[r for r in rows if valid(r)])
    except sqlite3.Error:
        # External backfill can still supply the missing bars.
        return

def save(db,symbol,rows):
    if not all(valid(r) for r in rows): raise ValueError("Invalid candle cache row")
    with db:
        db.executemany('INSERT OR IGNORE INTO outcome_candles VALUES (?,?,?,?,?,?,?)',[(symbol,*r) for r in rows])

def cached(db,symbol,start,end):
    return {r['t']:row_tuple(r) for r in db.execute('SELECT t,o,h,l,c,v FROM outcome_candles WHERE symbol=? AND t>=? AND t<? ORDER BY t',(symbol,start,end))}

def metrics(rows,anchor_close):
    if not rows or not all(valid(r) for r in rows) or any(b[0]-a[0]!=BAR for a,b in zip(rows,rows[1:])):
        raise ValueError('Incomplete or invalid data')
    ref=rows[0][1]
    high=max(r[2] for r in rows); low=min(r[3] for r in rows); close_peak=max(r[4] for r in rows); final=rows[-1][4]
    pct=lambda p:round((p/ref-1)*100,6)
    out={'reference_open':ref,'anchor_close':anchor_close,'open_vs_anchor_close_pct':round((ref/anchor_close-1)*100,6),
         'peak_high_pct':pct(high),'peak_close_pct':pct(close_peak),'trough_low_pct':pct(low),'end_close_pct':pct(final)}
    for target in TARGETS:
        threshold=ref*(1+target/100)
        out[f'high_hit_{target}']=high>=threshold
        out[f'close_hit_{target}']=close_peak>=threshold
    # Path order diagnostic at predeclared thresholds; same-bar ordering unknown.
    upside=next((i for i,r in enumerate(rows) if r[2]>=ref*1.2),None)
    downside=next((i for i,r in enumerate(rows) if r[3]<=ref*.95),None)
    out['first_20up_vs_5down']=('NEITHER' if upside is None and downside is None else
        'DOWN_ONLY' if upside is None else 'UP_ONLY' if downside is None else
        'SAME_BAR_AMBIGUOUS' if downside==upside else 'UP_FIRST' if upside<downside else 'DOWN_FIRST')
    out['minutes_to_high_20']=None if upside is None else upside*5 # opening of first crossing bar, not exact crossing time
    return out

def fetch_missing(db,client,symbol,start,end,budget):
    records=cached(db,symbol,start,end)
    expected=set(range(start,end,BAR))
    last_cursor=None
    while expected-records.keys() and budget[0]>0:
        cursor=(max(expected-records.keys())+BAR)*1000
        if last_cursor is not None and cursor>=last_cursor: break
        last_cursor=cursor; budget[0]-=1
        page=collector.public(client,'/api/v1/market/candles',{'instId':symbol,'bar':'5m','limit':'100','after':str(cursor)})
        if not page: break
        oldest=min(int(x[0]) for x in page)
        if oldest>=cursor: raise ValueError('Pagination did not progress')
        new=[]
        for x in page:
            if len(x)<9 or str(x[-1])!='1': continue
            ms=int(x[0]); r=(ms//1000,*(float(v) for v in x[1:6]))
            if ms%1000 or not valid(r): raise ValueError('Invalid candle')
            if start<=r[0]<end:
                new.append(r)
        save(db,symbol,new)
        records=cached(db,symbol,start,end)
        if oldest<=start*1000: break
    return records

def evaluate_due(db,now,client,source=SOURCE,max_requests=MAX_REQUESTS):
    budget=[max_requests]
    # Delay until the final candle could be confirmed. Oldest due first.
    due=db.execute("""SELECT o.*,e.symbol,e.start_ts,e.anchor_close FROM outcomes o
        JOIN events e ON e.id=o.event_id
        WHERE o.status IN ('PENDING','MISSING') AND o.end_ts+30<=? AND o.next_retry<=?
        ORDER BY o.end_ts,o.attempts,o.event_id LIMIT 120""",(now,now)).fetchall()
    completed=0
    for o in due:
        symbol=o['symbol']; start=o['start_ts']; end=o['end_ts']
        copy_source(db,symbol,start,end,source)
        records=cached(db,symbol,start,end)
        expected=list(range(start,end,BAR)); error=None
        if any(t not in records for t in expected) and budget[0]>0:
            try:
                records=fetch_missing(db,client,symbol,start,end,budget)
            except httpx.HTTPStatusError as exc:
                error='RATE_LIMITED' if exc.response.status_code==429 else 'PROVIDER_ERROR'
                if exc.response.status_code==429: budget[0]=0
            except (httpx.HTTPError,ValueError,KeyError,TypeError,IndexError,OverflowError):
                error='PROVIDER_OR_DATA_ERROR'
            records=cached(db,symbol,start,end)
        count=sum(t in records for t in expected)
        payload=None
        if count==len(expected):
            try:
                payload=metrics([records[t] for t in expected],o['anchor_close'])
            except ValueError:
                error='INVALID_CANDLES'
        if payload is not None:
            status='COMPLETE'; completed+=1; retry=0
        else:
            status='INCOMPLETE_FINAL' if o['attempts']>=4 and now-end>48*3600 else 'MISSING'
            retry=now+300; error=error or ('REQUEST_BUDGET' if budget[0]<=0 else 'CANDLE_GAP')
        with db:
            db.execute('''UPDATE outcomes SET status=?,attempts=attempts+1,next_retry=?,observed_bars=?,
                evaluated_at=?,metrics_json=?,error=? WHERE event_id=? AND horizon_hours=?''',
                (status,retry,count,iso(now),json.dumps(payload,allow_nan=False) if payload is not None else None,error,o['event_id'],o['horizon_hours']))
        if status=='COMPLETE':
            print('LABEL',symbol,o['horizon_hours'],'h','high',payload['peak_high_pct'],'close',payload['peak_close_pct'],'end',payload['end_close_pct'],flush=True)
    return completed,max_requests-budget[0]

def run():
    with closing(connect()) as db:
        now=int(time.time())
        try:
            registered=register(db,json.loads(WATCH.read_text()),now)
        except (OSError,ValueError,KeyError,TypeError):
            registered=0; print('WATCH UNAVAILABLE OR INVALID',flush=True)
        # Keep public requests strictly bounded; no provider traffic if none due.
        with httpx.Client(timeout=8,follow_redirects=False) as client:
            finished,requests=evaluate_due(db,now,client)
        print('FORWARD',registered,'new events;',finished,'completed outcomes;',requests,'public candle requests',flush=True)

def status():
    if not DB.is_file():
        print('Forward database not initialized. Start the timer first.'); return
    with closing(read_only(DB)) as db:
        print('=== SIMMER PROSPECTIVE RESEARCH ===')
        print('Started:',db.execute("SELECT value FROM metadata WHERE key='started_at'").fetchone()[0])
        print('Events / Markets:',*db.execute('SELECT COUNT(*),COUNT(DISTINCT symbol) FROM events').fetchone())
        print('Baseline / 24h candidate / 72h candidate:',*db.execute('SELECT COALESCE(SUM(baseline),0),COALESCE(SUM(candidate24),0),COALESCE(SUM(candidate72),0) FROM events').fetchone())
        print('Outcome statuses:')
        for r in db.execute('SELECT horizon_hours,status,COUNT(*) FROM outcomes GROUP BY 1,2 ORDER BY 1,2'): print(*r,sep=' | ')
        print('Recent events (UTC, future window start):')
        for r in db.execute('SELECT symbol,stage24,stage72,baseline,candidate24,candidate72,start_ts FROM events ORDER BY id DESC LIMIT 16'):
            print(*tuple(r)[:-1],iso(r['start_ts']),sep=' | ')
        print('Completed labels by cohort (cohorts may overlap; not independent trades):')
        for name,condition in [('baseline nonshape',"e.baseline=1 AND e.stage24!='SIMMER' AND e.stage72!='SIMMER'"),('24h SIMMER','e.candidate24=1'),('72h SIMMER','e.candidate72=1')]:
            for r in db.execute(f'''SELECT o.horizon_hours,COUNT(*),
                SUM(json_extract(o.metrics_json,'$.high_hit_20')),SUM(json_extract(o.metrics_json,'$.close_hit_20')),
                ROUND(AVG(json_extract(o.metrics_json,'$.end_close_pct')),3)
                FROM outcomes o JOIN events e ON e.id=o.event_id WHERE o.status='COMPLETE' AND {condition}
                GROUP BY 1 ORDER BY 1'''):
                print(name,*r,sep=' | ')
        print('Columns: cohort | horizon h | complete | high>=20% | close>=20% | mean terminal %')
        print('Missing outcomes excluded; not profit, fill, or live signal.')

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--status',action='store_true'); args=p.parse_args()
    status() if args.status else run()
