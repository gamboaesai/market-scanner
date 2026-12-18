"""Read-only paper-fill and volume alerts; no execution or exchange calls."""
import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta
from pathlib import Path
import fcntl
import math
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'data'
CONTROLS = DATA / 'notifications/notifications.db'
LEDGER = DATA / 'notifications/alert_monitor.db'
PAPER = DATA / 'execution_pilot_100.db'
MARKET = DATA / 'market_history.db'
CHANNELS = ('strategy-signals', 'volume-alerts')
FRESH_SECONDS = 600
VOLUME_THRESHOLD = 3.0
VOLUME_REPEAT_SECONDS = 1800


def now_utc():
    return datetime.now(timezone.utc)


def timestamp(value):
    d = datetime.fromisoformat(value)
    if d.tzinfo is None:
        raise ValueError('Timestamp missing timezone')
    return d.astimezone(timezone.utc)


def fresh(value, now, since):
    try:
        t = timestamp(value)
        return t >= since and -5 <= (now-t).total_seconds() <= FRESH_SECONDS
    except (ValueError, TypeError):
        return False


def readonly(path):
    conn = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def ledger(path=LEDGER):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    path.chmod(0o600)
    conn.row_factory = sqlite3.Row
    conn.executescript('''
      CREATE TABLE IF NOT EXISTS activation (channel TEXT PRIMARY KEY, since TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS alerts (channel TEXT NOT NULL, event_key TEXT NOT NULL,
        symbol TEXT NOT NULL, attempted_at TEXT NOT NULL, status TEXT NOT NULL,
        PRIMARY KEY(channel,event_key));
      CREATE INDEX IF NOT EXISTS alerts_channel_time ON alerts(channel,attempted_at);
    ''')
    return conn


def controls():
    with closing(readonly(CONTROLS)) as db:
        return {r['channel']: (bool(r['enabled']), max(0,int(r['cooldown_seconds']))) for r in db.execute('SELECT channel, enabled, cooldown_seconds FROM publishing_controls') if r['channel'] in CHANNELS}


def change_control(db, channel, enabled):
    from app.notifications.discord import load_webhook
    if enabled:
        load_webhook(channel)  # never print URL
    with closing(sqlite3.connect(CONTROLS.resolve().as_uri()+'?mode=rw', uri=True, timeout=10)) as ctl:
        # Record cutoff before opening the publishing gate. Never replay old observations.
        if enabled:
            db.execute('INSERT INTO activation VALUES (?,?) ON CONFLICT(channel) DO UPDATE SET since=excluded.since', (channel, now_utc().isoformat()))
            db.commit()
        with ctl:
            cur=ctl.execute('UPDATE publishing_controls SET enabled=? WHERE channel=?',(int(enabled),channel))
            if cur.rowcount != 1:
                raise ValueError('Missing publishing control')
    print(f'{channel}: {"ENABLED" if enabled else "DISABLED"}')


def valid_symbol(value):
    return isinstance(value,str) and re.fullmatch(r'[A-Z0-9]{1,30}-USDT',value) is not None


def paper_events(path, now, since):
    with closing(readonly(path)) as db:
        meta=dict(db.execute('SELECT key,value FROM metadata').fetchall())
        if meta.get('execution_mode')!='PAPER' or meta.get('execution_model')!='FORWARD_ORDERBOOK_PAPER':
            raise ValueError('Not the expected paper database')
        rows=db.execute('''SELECT id, symbol, strategy, direction, entry_time, entry_price,
                         stop_loss, take_profit, status, exit_time, exit_price, exit_reason
                         FROM positions ORDER BY id DESC LIMIT 1000''').fetchall()
    events=[]
    for r in rows:
        if not valid_symbol(r['symbol']): continue
        if fresh(r['entry_time'],now,since):
            events.append((f'entry:{r["id"]}:{r["entry_time"]}',r['symbol'],r['entry_time'],
                f'PAPER ENTRY • {r["symbol"]}',
                f'{r["strategy"]} · {r["direction"]}\nEntry: {r["entry_price"]}\nStop: {r["stop_loss"]} · Target: {r["take_profit"]}\nRecorded: {r["entry_time"]}'))
        if r['status']=='CLOSED' and fresh(r['exit_time'],now,since):
            events.append((f'exit:{r["id"]}:{r["exit_time"]}',r['symbol'],r['exit_time'],
                f'PAPER EXIT • {r["symbol"]}',
                f'{r["strategy"]} · {r["exit_reason"]}\nExit: {r["exit_price"]}\nRecorded: {r["exit_time"]}'))
    return sorted(events,key=lambda e:timestamp(e[2]))


def volume_events(path, now, since):
    with closing(readonly(path)) as db:
        rows=db.execute('''SELECT id, timestamp, symbol, price, rvol_5m, rvol_15m
          FROM snapshots ORDER BY id DESC LIMIT 3000''').fetchall()
    latest={}
    for r in rows:
        if valid_symbol(r['symbol']) and fresh(r['timestamp'],now,since):
            prior=latest.get(r['symbol'])
            if prior is None or timestamp(r['timestamp'])>timestamp(prior['timestamp']): latest[r['symbol']]=r
    result=[]
    for sym,r in latest.items():
        try:
            rel=float(r['rvol_5m']); price=float(r['price'])
            if not math.isfinite(rel) or rel<VOLUME_THRESHOLD or not math.isfinite(price) or price<=0: continue
            try:
                r15=float(r['rvol_15m']); r15text=f'{r15:.2f}x' if math.isfinite(r15) and r15>=0 else 'unavailable'
            except (ValueError,TypeError): r15text='unavailable'
            result.append((rel,(f'volume:{sym}:{r["timestamp"]}',sym,r['timestamp'],sym,
                f'5m relative volume: {rel:.2f}x · 15m: {r15text}\nObserved price: {price:.10g} USDT\nScan: {r["timestamp"]}')))
        except (ValueError,TypeError,OverflowError): continue
    return [item for _,item in sorted(result,key=lambda z:z[0],reverse=True)]


def dispatch(db, channel, events, now, cooldown, sender, builder):
    last=db.execute('SELECT MAX(attempted_at) FROM alerts WHERE channel=?',(channel,)).fetchone()[0]
    if last and (now-timestamp(last)).total_seconds()<cooldown: return 0
    selected=[]
    for e in events:
        if db.execute('SELECT 1 FROM alerts WHERE channel=? AND event_key=?',(channel,e[0])).fetchone(): continue
        if channel=='volume-alerts':
            last_symbol=db.execute('SELECT MAX(attempted_at) FROM alerts WHERE channel=? AND symbol=?',(channel,e[1])).fetchone()[0]
            if last_symbol and (now-timestamp(last_symbol)).total_seconds()<VOLUME_REPEAT_SECONDS: continue
        selected.append(e)
        if len(selected)==5: break
    if not selected: return 0
    title='LIMITLESS | PAPER EXECUTION' if channel=='strategy-signals' else 'LIMITLESS | VOLUME ANOMALIES'
    desc='Recorded simulated fills/exits. Not live orders or trade recommendations.' if channel=='strategy-signals' else 'Unusual scanner relative volume. Direction and profitability are not established.'
    payload=builder(channel,title,desc,[{'name':e[3][:256],'value':e[4][:1024],'inline':False} for e in selected])
    # Commit before sending: ambiguous or interrupted deliveries are not replayed.
    with db:
        db.executemany('INSERT INTO alerts VALUES (?,?,?,?,?)',[(channel,e[0],e[1],now.isoformat(),'ATTEMPTED') for e in selected])
    try:
        ok,_=sender(channel,payload)
    except Exception:
        ok=False
    with db:
        db.executemany('UPDATE alerts SET status=? WHERE channel=? AND event_key=?', [('DELIVERED' if ok else 'UNCONFIRMED',channel,e[0]) for e in selected])
    print(f'{channel}: {len(selected)} events | {"DELIVERED" if ok else "UNCONFIRMED"}',flush=True)
    return len(selected)


def run(db, preview=False):
    from app.notifications.discord import send_notification, build_message
    now=now_utc(); config=controls(); errors=0
    for channel in CHANNELS:
        try:
            enabled,cooldown=config.get(channel,(False,300))
            activation=db.execute('SELECT since FROM activation WHERE channel=?',(channel,)).fetchone()
            if not preview and (not enabled or not activation): continue
            since=timestamp(activation[0]) if activation and not preview else now-timedelta(seconds=FRESH_SECONDS)
            events=paper_events(PAPER,now,since) if channel=='strategy-signals' else volume_events(MARKET,now,since)
            if preview:
                print(f'{channel}: {len(events)} recent candidates (preview only; not sent)')
                for event in events[:5]: print(event[3],event[2])
            else:
                dispatch(db,channel,events,now,cooldown,send_notification,build_message)
        except (sqlite3.Error,ValueError,OSError,TypeError,KeyError) as exc:
            errors+=1; print(f'{channel}: unavailable ({type(exc).__name__})',flush=True)
    return errors


def main():
    p=argparse.ArgumentParser(); mode=p.add_mutually_exclusive_group()
    mode.add_argument('--enable',choices=CHANNELS,nargs='+'); mode.add_argument('--disable',choices=CHANNELS,nargs='+'); mode.add_argument('--status',action='store_true'); mode.add_argument('--preview',action='store_true')
    args=p.parse_args()
    # Serialize CLI and timer instances, including the send and its ledger claim.
    LEDGER.parent.mkdir(parents=True,exist_ok=True)
    with (LEDGER.parent/'alert_monitor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        with closing(ledger()) as db:
            if args.enable or args.disable:
                for c in args.enable or args.disable: change_control(db,c,bool(args.enable))
            elif args.status:
                for c,(enabled,cooldown) in controls().items():
                    a=db.execute('SELECT since FROM activation WHERE channel=?',(c,)).fetchone()
                    print(f'{c}: {"ENABLED" if enabled and a else "DISABLED"} | cooldown {cooldown}s | start {a[0] if a else "not activated"}')
                for r in db.execute('SELECT channel,status,COUNT(*) FROM alerts GROUP BY channel,status'): print(*r,sep=' | ')
            else: return int(bool(run(db,args.preview)))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
