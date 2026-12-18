"""Publish fresh, automatically observed SIMMER lifecycle changes, read only."""
import argparse
from contextlib import closing
from datetime import timedelta
import fcntl
import json
import math
import sqlite3

from app.notifications import monitor as m

CHANNEL = 'market-radar'
WATCH = m.DATA / 'simmer/watch.json'
FRESH = 900
REPEAT = 1800
STAGES = {'NO_IMPULSE','IMPULSE','PULLBACK','SIMMER','EXPANSION_CANDIDATE','FAILED_STRUCTURE'}
VERSION = '0.1.0'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS simmer_alert_state (
 symbol TEXT NOT NULL, hours INTEGER NOT NULL, version TEXT NOT NULL,
 stage TEXT NOT NULL, observed_at TEXT NOT NULL, PRIMARY KEY(symbol,hours)
);
CREATE TABLE IF NOT EXISTS simmer_alert_queue (
 event_key TEXT PRIMARY KEY, symbol TEXT NOT NULL, hours INTEGER NOT NULL,
 kind TEXT NOT NULL, observed_at TEXT NOT NULL, title TEXT NOT NULL,
 body TEXT NOT NULL, status TEXT NOT NULL, attempted_at TEXT
);
CREATE INDEX IF NOT EXISTS simmer_alert_queue_status ON simmer_alert_queue(status,observed_at);
CREATE INDEX IF NOT EXISTS simmer_alert_repeat ON simmer_alert_queue(symbol,hours,kind,observed_at);
'''


def init(db):
    db.executescript(SCHEMA)


def recent(ts, now):
    return -5 <= (now-ts).total_seconds() <= FRESH


def fmt(value, suffix=''):
    try:
        n=float(value)
        return f'{n:.2f}{suffix}' if math.isfinite(n) else 'unavailable'
    except (TypeError,ValueError,OverflowError):
        return 'unavailable'


def rows(snapshot, now):
    """Use only live automatic watch observations, never on-demand/historical replay."""
    if snapshot.get('mode') != 'RESEARCH' or snapshot.get('provider') != 'BLOFIN' or snapshot.get('execution_eligible') is not False:
        raise ValueError('Unexpected research watch snapshot')
    updated=m.timestamp(snapshot['updated_at'])
    if not recent(updated,now):
        raise ValueError('Watch snapshot stale')
    if not isinstance(snapshot.get('markets'),list) or len(snapshot['markets'])>100:
        raise ValueError('Unexpected watch markets')
    result={}
    for item in snapshot['markets']:
        try:
            symbol=item['symbol']; when=m.timestamp(item['as_of']); price=float(item['last_close'])
            if not m.valid_symbol(symbol) or item.get('mode')!='RESEARCH' or item.get('execution_eligible') is not False or item.get('version')!=VERSION:
                continue
            if not recent(when,now) or when>updated+timedelta(seconds=5) or not math.isfinite(price) or price<=0:
                continue
            for w in item['windows']:
                hours=w['hours']; stage=w['stage']
                if hours not in (24,72) or stage not in STAGES or item['covered_bars'] < hours*12:
                    continue
                key=(symbol,hours)
                row={'symbol':symbol,'hours':hours,'stage':stage,'when':when,'version':VERSION,'price':price,'window':w,'similarities':item.get('similarities') or {},'volume':item.get('rvol_24h_median')}
                if key not in result or when>result[key]['when']: result[key]=row
        except (TypeError,ValueError,KeyError,AttributeError,OverflowError):
            continue
    return list(result.values())


def load(now):
    return rows(json.loads(WATCH.read_text()),now)


def event_kind(old,new,gap):
    # A gap or a newly rotated-in market cannot establish a continuous transition.
    if old is None or gap>FRESH:
        return 'FIRST_SIMMER' if new=='SIMMER' and old!='SIMMER' else None
    if old==new: return None
    if new=='SIMMER': return 'ENTER_SIMMER'
    if new=='EXPANSION_CANDIDATE': return 'EXPANSION_CANDIDATE'
    if new=='FAILED_STRUCTURE' and old in ('SIMMER','EXPANSION_CANDIDATE'): return 'STRUCTURE_FAILED'
    if old=='SIMMER': return 'SIMMER_CLEARED'
    return None


def message(row,kind,old):
    name={
        'FIRST_SIMMER':'SIMMER FIRST OBSERVED','ENTER_SIMMER':'SIMMER DETECTED',
        'EXPANSION_CANDIDATE':'EXPANSION CANDIDATE','STRUCTURE_FAILED':'STRUCTURE FAILED',
        'SIMMER_CLEARED':'SIMMER CONDITION CLEARED',
    }[kind]
    w=row['window']; r=row['similarities']
    lines=[
        f'Window: {row["hours"]}h · {row["stage"]}',
        'First fresh observation; earlier state unknown.' if kind=='FIRST_SIMMER' else f'Previous observed stage: {old}',
        f'Completed close: {row["price"]:.10g} USDT',
        f'Impulse {fmt(w.get("impulse_pct"),"%")} · Retracement {fmt(w.get("retracement_pct"),"%")} · Recovery {fmt(w.get("recovery_pct"),"%")}',
        f'5m volume / prior 24h median: {fmt(row["volume"],"x")}',
    ]
    for ref in ('BANK','EDEN'):
        comp=r.get(ref,{}) if isinstance(r,dict) else {}
        if isinstance(comp,dict) and comp:
            lines.append(f'{ref} 72h correlation: shape {fmt(comp.get("level_r"))} · log returns {fmt(comp.get("return_r"))}')
    lines.append(f'Completed candle through: {row["when"].isoformat()}')
    return f'{name} • {row["symbol"]}', '\n'.join(lines)


def observe(db, observations, since, seed=False):
    count=0
    with db:
        for r in observations:
            when=r['when']; stamp=when.isoformat(); symbol=r['symbol']; hours=r['hours']; stage=r['stage']
            if not seed and when<since: continue
            old=db.execute('SELECT * FROM simmer_alert_state WHERE symbol=? AND hours=?',(symbol,hours)).fetchone()
            if old and m.timestamp(old['observed_at'])>=when and not seed: continue
            previous=old['stage'] if old and old['version']==r['version'] else None
            gap=(when-m.timestamp(old['observed_at'])).total_seconds() if old else FRESH+1
            kind=None if seed else event_kind(previous,stage,gap)
            db.execute('''INSERT INTO simmer_alert_state VALUES (?,?,?,?,?)
                ON CONFLICT(symbol,hours) DO UPDATE SET version=excluded.version, stage=excluded.stage, observed_at=excluded.observed_at''',
                (symbol,hours,r['version'],stage,stamp))
            if not kind: continue
            # Treat first-seen and entered SIMMER as the same kind for repeat suppression.
            family='SIMMER' if kind in ('FIRST_SIMMER','ENTER_SIMMER') else kind
            keys=('FIRST_SIMMER','ENTER_SIMMER') if family=='SIMMER' else (kind,kind)
            last=db.execute('''SELECT MAX(observed_at) FROM simmer_alert_queue
                WHERE symbol=? AND hours=? AND kind IN (?,?) AND status NOT IN ('CANCELLED','EXPIRED')''',(symbol,hours,*keys)).fetchone()[0]
            if last and (when-m.timestamp(last)).total_seconds()<REPEAT: continue
            title,body=message(r,kind,previous)
            event_key=f'simmer:{symbol}:{hours}:{r["version"]}:{stamp}:{kind}'
            cur=db.execute('INSERT OR IGNORE INTO simmer_alert_queue VALUES (?,?,?,?,?,?,?,\'PENDING\',NULL)',
                (event_key,symbol,hours,kind,stamp,title,body))
            count+=cur.rowcount
    return count


def dispatch(db, now, since, cooldown, sender, builder, chart_sender=None):
    with db:
        db.execute("UPDATE simmer_alert_queue SET status='EXPIRED' WHERE status='PENDING' AND (observed_at<? OR observed_at<?)",((now-timedelta(seconds=FRESH)).isoformat(),since.isoformat()))
    last=db.execute('SELECT MAX(attempted_at) FROM alerts WHERE channel=?',(CHANNEL,)).fetchone()[0]
    if last and (now-m.timestamp(last)).total_seconds()<cooldown: return 0
    batch=db.execute("SELECT * FROM simmer_alert_queue WHERE status='PENDING' ORDER BY observed_at,event_key LIMIT 5").fetchall()
    if not batch: return 0
    payload=builder(CHANNEL,'LIMITLESS | SIMMER RADAR',
        'Completed-candle research observations. Expansion candidates are not confirmed breakouts; no live orders or trade recommendations.',
        [{'name':r['title'][:256],'value':r['body'][:1024],'inline':False} for r in batch])
    # Claim before network delivery. If interrupted, do not replay ambiguously delivered alerts.
    with db:
        for r in batch:
            db.execute("UPDATE simmer_alert_queue SET status='ATTEMPTED',attempted_at=? WHERE event_key=?",(now.isoformat(),r['event_key']))
            db.execute("INSERT INTO alerts VALUES (?,?,?,?,?)",(CHANNEL,r['event_key'],r['symbol'],now.isoformat(),'ATTEMPTED'))
    try: ok,_=(chart_sender(CHANNEL,payload,batch) if chart_sender is not None else sender(CHANNEL,payload))
    except Exception: ok=False
    status='DELIVERED' if ok else 'UNCONFIRMED'
    with db:
        for r in batch:
            db.execute('UPDATE simmer_alert_queue SET status=? WHERE event_key=?',(status,r['event_key']))
            db.execute('UPDATE alerts SET status=? WHERE channel=? AND event_key=?',(status,CHANNEL,r['event_key']))
    print(f'{CHANNEL}: {len(batch)} SIMMER events | {status}',flush=True)
    return len(batch)


def gate():
    with closing(m.readonly(m.CONTROLS)) as db:
        row=db.execute('SELECT enabled,cooldown_seconds FROM publishing_controls WHERE channel=?',(CHANNEL,)).fetchone()
    if row is None: raise ValueError('Market-radar publishing control missing')
    return bool(row['enabled']),max(0,int(row['cooldown_seconds']))


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    for arg in ('enable','disable','preview','status'):
        group.add_argument('--'+arg,action='store_true')
    args=parser.parse_args()
    from app.notifications.discord import load_webhook, send_notification, build_message
    from app.notifications.chart_alerts import send_with_charts
    m.LEDGER.parent.mkdir(parents=True,exist_ok=True)
    try:
        with (m.LEDGER.parent/'alert_monitor.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            with closing(m.ledger()) as db:
                init(db); now=m.now_utc()
                enabled,cooldown=gate()
                active=db.execute('SELECT since FROM activation WHERE channel=?',(CHANNEL,)).fetchone()
                if args.preview:
                    data=load(now)
                    print('SIMMER automatic watch preview (no messages sent)')
                    for r in sorted(data,key=lambda r:(r['symbol'],r['hours'])):
                        print(r['symbol'],r['hours'],'h',r['stage'],r['when'].isoformat())
                    print('Fresh window observations:',len(data))
                elif args.enable:
                    if enabled and active:
                        print('Already enabled; existing state preserved.'); return 0
                    load_webhook(CHANNEL)
                    data=load(now)
                    if not data: raise ValueError('No fresh observations; wait for next automatic collector run')
                    with db:
                        db.execute('DELETE FROM simmer_alert_state')
                        db.execute("UPDATE simmer_alert_queue SET status='CANCELLED' WHERE status='PENDING'")
                    observe(db,data,now,seed=True)
                    m.change_control(db,CHANNEL,True)
                    print(f'Baseline seeded: {len(data)} current window observations; no historical alerts sent.')
                elif args.disable:
                    m.change_control(db,CHANNEL,False)
                    with db: db.execute("UPDATE simmer_alert_queue SET status='CANCELLED' WHERE status='PENDING'")
                elif args.status:
                    print('SIMMER alerts:', 'ENABLED' if enabled and active else 'DISABLED','| channel cooldown',cooldown,'seconds')
                    print('Tracked windows:',db.execute('SELECT COUNT(*) FROM simmer_alert_state').fetchone()[0])
                    for r in db.execute('SELECT status,COUNT(*) FROM simmer_alert_queue GROUP BY status'):
                        print(*r,sep=' | ')
                elif enabled and active:
                    since=m.timestamp(active['since'])
                    data=load(now)
                    if not data: print('No fresh SIMMER observations',flush=True); return 0
                    count=observe(db,data,since)
                    if count: print('New SIMMER events:',count,flush=True)
                    dispatch(db,now,since,cooldown,send_notification,build_message,chart_sender=send_with_charts)
        return 0
    except (OSError,ValueError,sqlite3.Error,TypeError,KeyError,AttributeError) as exc:
        # Never log URL or raw provider errors.
        print('SIMMER alerts unavailable:',type(exc).__name__,flush=True)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
