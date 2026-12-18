"""Previous complete UTC accounting day; read-only paper ledger, opt-in publishing."""
import argparse
from contextlib import closing
from datetime import datetime, timezone, timedelta, time
from decimal import Decimal, InvalidOperation
from pathlib import Path
import fcntl
import re
import sqlite3
import httpx
from app.notifications import monitor as m

SHORT=m.DATA/'execution_short_pilot_100.db'
SECRET=Path.home()/'.config/limitless/discord-performance.secret'
MODEL_LONG='FORWARD_ORDERBOOK_PAPER'
MODEL_SHORT='BANK003_FORWARD_ORDERBOOK_PAPER'
D=Decimal


def dec(v):
    d=D(str(v))
    if not d.is_finite(): raise ValueError('Non-finite paper amount')
    return d


def period(now):
    end=datetime.combine(now.astimezone(timezone.utc).date(),time.min,timezone.utc)
    return end-timedelta(days=1),end


def summarize(path,model,start,end):
    with closing(m.readonly(path)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        meta=dict(db.execute('SELECT key,value FROM metadata'))
        if meta.get('execution_mode')!='PAPER' or meta.get('execution_model')!=model:
            raise ValueError('Unexpected paper identity')
        if model==MODEL_LONG:
            account=db.execute('SELECT initial_capital,created_at FROM account WHERE id=1').fetchone()
            if account is None: raise ValueError('Paper account missing')
            initial=dec(account['initial_capital']); created=m.timestamp(account['created_at'])
        elif model==MODEL_SHORT:
            initial=dec(meta['initial_capital']); created=m.timestamp(meta['created_at'])
        else: raise ValueError('Unsupported model')
        if initial<=0: raise ValueError('Invalid capital')
        if created>=end: return None
        rows=db.execute('SELECT id,strategy,direction,status,entry_time,exit_time,realized_pnl,entry_fee,exit_fee FROM positions').fetchall()
    closes=[]; entries=0; open_end=0
    for r in rows:
        expected='LONG' if model==MODEL_LONG else 'SHORT'
        if r['direction']!=expected: raise ValueError('Unexpected position direction')
        entry=m.timestamp(r['entry_time'])
        if entry>=end: continue
        entries+=int(start<=entry<end)
        if r['status']=='CLOSED':
            exit=m.timestamp(r['exit_time'])
            if exit<entry: raise ValueError('Invalid trade chronology')
            if exit<end:
                pnl=dec(r['realized_pnl']); fees=dec(r['entry_fee'])+dec(r['exit_fee'])
                if fees<0: raise ValueError('Invalid fees')
                closes.append((exit,r['id'],pnl,fees))
            else: open_end+=1
        elif r['status']=='OPEN': open_end+=1
        else: raise ValueError('Unexpected position status')
    closes.sort(key=lambda r:(r[0],r[1]))
    before=sum((r[2] for r in closes if r[0]<start),D(0))
    day=[r for r in closes if start<=r[0]<end]
    realized=sum((r[2] for r in day),D(0)); fees=sum((r[3] for r in day),D(0))
    wins=sum(r[2]>0 for r in day); losses=sum(r[2]<0 for r in day)
    gross_profit=sum((r[2] for r in day if r[2]>0),D(0))
    gross_loss=-sum((r[2] for r in day if r[2]<0),D(0))
    opening=initial+before; equity=opening; peak=opening; dd=D(0)
    for _,_,pnl,_ in day:
        equity+=pnl; peak=max(peak,equity)
        if peak>0: dd=max(dd,(peak-equity)/peak*100)
    return {'entries':entries,'closed':len(day),'wins':wins,'losses':losses,
            'flat':len(day)-wins-losses,'net_pnl':realized,'fees':fees,
            'win_rate':D(wins)/len(day)*100 if day else None,
            'profit_factor':gross_profit/gross_loss if gross_loss else None,
            'daily_return':realized/opening*100 if opening>0 else None,
            'drawdown':dd if opening>0 else None,
            'open_at_end':open_end,'cumulative_return':(before+realized)/initial*100,
            'partial':created>start}


def value(n,fmt,suffix=''):
    return 'N/A' if n is None else format(n,fmt)+suffix


def account_text(r):
    if r is None: return 'Not initialized during this UTC reporting day.'
    return '\n'.join([
        f'Entries: {r["entries"]} | Closed: {r["closed"]} | Open at cutoff: {r["open_at_end"]}',
        f'Wins {r["wins"]} | Losses {r["losses"]} | Flat {r["flat"]}',
        f'Win rate: {value(r["win_rate"],".1f","%")} | Profit factor: {value(r["profit_factor"],".2f")}',
        f'Net realized P&L: {r["net_pnl"]:+.4f} USDT | Closed-trade fees: {r["fees"]:.4f} USDT',
        f'Daily realized return: {value(r["daily_return"],"+.2f","%")} | Realized drawdown: {value(r["drawdown"],".2f","%")}',
        f'Pilot cumulative realized return: {r["cumulative_return"]:+.2f}%',
        'Partial day: pilot initialized during the reporting window.' if r['partial'] else 'Recorded trades only; excludes unrealized P&L.',
    ])


def make_payload(now,long_path=m.PAPER,short_path=SHORT):
    start,end=period(now)
    fields=[]
    for label,path,model in [
        ('LONG PAPER PILOT',long_path,MODEL_LONG),
        ('SHORT PAPER PILOT · BANK-003',short_path,MODEL_SHORT),
    ]:
        if model==MODEL_SHORT and not path.exists():
            fields.append({'name':label,'value':'Separate pilot not initialized. No results reported.','inline':False})
            continue
        try:
            r=summarize(path,model,start,end)
            fields.append({'name':label,'value':account_text(r),'inline':False})
        except (OSError,ValueError,TypeError,KeyError,InvalidOperation,sqlite3.Error,ArithmeticError) as exc:
            # Fail closed for the required long pilot; don't turn unavailable into zero.
            if model==MODEL_LONG: raise ValueError('Long paper ledger unavailable or incompatible') from None
            fields.append({'name':label,'value':'Unavailable; no results reported.','inline':False})
            print('Short recap unavailable:',type(exc).__name__,flush=True)
    return start.date().isoformat(),{
        'username':'Limitless Intelligence','allowed_mentions':{'parse':[]},
        'embeds':[{
            'title':'LIMITLESS | DAILY PAPER PERFORMANCE',
            'description':f'{start.date().isoformat()} UTC | 00:00 to next 00:00 UTC\nSeparate simulated portfolios. Not live returns.',
            'color':3447003, 'fields':fields,
            'footer':{'text':'SDDT | Research only | Drawdown uses realized equity, not intraday mark-to-market'},
            'timestamp':now.isoformat(),
        }]
    }


def webhook(path=SECRET):
    if not path.is_file() or path.is_symlink() or path.stat().st_mode&0o077:
        raise ValueError('Missing or insecure performance webhook file')
    url=path.read_text().strip()
    if not re.fullmatch(r'https://discord\.com/api/webhooks/[0-9]+/[A-Za-z0-9_-]+',url):
        raise ValueError('Invalid performance webhook')
    return url


def send(payload,post=None):
    try:
        response=(post or httpx.post)(webhook(),json=payload,timeout=15,follow_redirects=False)
        return response.status_code in (200,204)
    except (OSError,ValueError,httpx.HTTPError): return False


def initialize(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS daily_recap_control(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL CHECK(enabled IN(0,1)));
        INSERT OR IGNORE INTO daily_recap_control VALUES(1,0);
        CREATE TABLE IF NOT EXISTS daily_recap_delivery(day TEXT PRIMARY KEY,attempted_at TEXT NOT NULL,status TEXT NOT NULL);
    ''')


def enabled(db):
    return bool(db.execute('SELECT enabled FROM daily_recap_control WHERE id=1').fetchone()[0])


def publish(db,day,payload,now,sender=send):
    if not enabled(db): return 'DISABLED'
    with db:
        claimed=db.execute('INSERT OR IGNORE INTO daily_recap_delivery VALUES(?,?,?)',(day,now.isoformat(),'ATTEMPTED')).rowcount
    if not claimed: return 'ALREADY_ATTEMPTED'
    try: ok=sender(payload)
    except Exception: ok=False
    status='DELIVERED' if ok else 'UNCONFIRMED'
    with db: db.execute('UPDATE daily_recap_delivery SET status=? WHERE day=?',(status,day))
    return status


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    for flag in ('preview','enable','disable','status','publish'):
        group.add_argument('--'+flag,action='store_true')
    args=parser.parse_args()
    now=m.now_utc()
    try:
        if args.preview:
            day,payload=make_payload(now)
            print('PREVIEW ONLY — no Discord message sent')
            print(payload['embeds'][0]['description'])
            for field in payload['embeds'][0]['fields']:
                print('\n'+field['name']+'\n'+field['value'])
            return 0
        m.LEDGER.parent.mkdir(parents=True,exist_ok=True)
        with (m.LEDGER.parent/'daily_recap.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            with closing(m.ledger()) as db:
                initialize(db)
                if args.enable:
                    webhook()
                    make_payload(now)  # validate sources before activation
                    with db: db.execute('UPDATE daily_recap_control SET enabled=1 WHERE id=1')
                    print('Daily recap enabled; no message sent by this command.')
                elif args.disable:
                    with db: db.execute('UPDATE daily_recap_control SET enabled=0 WHERE id=1')
                    print('Daily recap disabled.')
                elif args.status:
                    print('Daily recap:', 'ENABLED' if enabled(db) else 'DISABLED')
                    for r in db.execute('SELECT day,status FROM daily_recap_delivery ORDER BY day DESC LIMIT 7'): print(*r,sep=' | ')
                elif enabled(db):
                    day,payload=make_payload(now)
                    print(day,publish(db,day,payload,now),flush=True)
                else: print('Daily recap disabled; no publication.')
        return 0
    except (OSError,ValueError,TypeError,KeyError,InvalidOperation,sqlite3.Error,ArithmeticError) as exc:
        print('Daily recap unavailable:',type(exc).__name__,flush=True)
        return 1


if __name__=='__main__': raise SystemExit(main())
