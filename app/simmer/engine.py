"""Point-in-time candle features; only supplied completed candles are used."""
import csv
import json
import math
import statistics as st
from datetime import datetime, timezone
from pathlib import Path

BAR = 300
VERSION = '0.1.0'


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def parse_ts(value):
    if isinstance(value, (int, float)):
        return int(value)
    return int(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp())


def valid(row):
    t, o, h, l, c, v = row
    return t % BAR == 0 and all(math.isfinite(x) for x in (o,h,l,c,v)) and 0 < l <= min(o,c) <= max(o,c) <= h and v >= 0


def load_archive(path):
    path = Path(path)
    if path.suffix == '.json':
        raw = json.loads(path.read_text())
    else:
        with path.open() as f:
            raw = list(csv.DictReader(f))
    rows = sorted((parse_ts(r.get('time', r.get('timestamp'))), *(float(r[k]) for k in ('open','high','low','close','volume'))) for r in raw)
    if not rows or len({r[0] for r in rows}) != len(rows) or not all(map(valid, rows)):
        raise ValueError(f'Invalid archive: {path.name}')
    return rows


def continuous(rows, n):
    if len(rows) < n:
        return None
    a = rows[-n:]
    return a if all(valid(r) for r in a) and all(b[0]-a[0] == BAR for a,b in zip(a,a[1:])) else None


def structure(rows, hours):
    n = hours * 12
    segment = continuous(rows, n)
    if segment is None:
        return {'hours':hours, 'stage':'INSUFFICIENT_DATA'}
    p = [r[4] for r in segment]
    # EXP-007 shape constraints, on completed candle closes rather than sparse scanner prices.
    base = min(p[:n//2]); peak_idx = max(range(n//2, n-n//12), key=p.__getitem__)
    peak = p[peak_idx]; trough = min(p[peak_idx+1:]); now = p[-1]
    impulse = 100*(peak/base-1)
    retrace = 100*(peak-trough)/(peak-base) if peak > base else None
    recovery = 100*(now-trough)/(peak-trough) if peak > trough else None
    if impulse < 25: stage = 'NO_IMPULSE'
    elif retrace is not None and retrace >= 100: stage = 'FAILED_STRUCTURE'
    elif retrace is not None and 25 <= retrace <= 80 and recovery is not None and recovery >= 100: stage = 'EXPANSION_CANDIDATE'
    elif retrace is not None and 25 <= retrace <= 80 and recovery is not None and recovery >= 40: stage = 'SIMMER'
    elif retrace is not None and retrace >= 25: stage = 'PULLBACK'
    else: stage = 'IMPULSE'
    return {'hours':hours,'stage':stage,'impulse_pct':round(impulse,3),'retracement_pct':round(retrace,3) if retrace is not None else None,'recovery_pct':round(recovery,3) if recovery is not None else None,'base':base,'peak':peak,'trough':trough}


def hourly_path(rows, hours=72):
    a = continuous(rows, hours*12+1)
    if a is None: return None
    return [math.log(a[i][4]) for i in range(0,len(a),12)]


def corr(a,b):
    if len(a)!=len(b) or len(a)<2: return None
    x=[v-st.mean(a) for v in a]; y=[v-st.mean(b) for v in b]
    den=math.sqrt(sum(v*v for v in x)*sum(v*v for v in y))
    return max(-1,min(1,sum(i*j for i,j in zip(x,y))/den)) if den else None


def reference(rows, peak_time):
    # Explicitly selected historical events; exclude the peak candle itself.
    peak = parse_ts(peak_time)
    before = [r for r in rows if r[0]+BAR<=peak]
    path = hourly_path(before)
    if path is None or before[-1][0]+BAR != peak: raise ValueError('Reference window incomplete')
    return {'anchor_utc':iso(peak),'log_path':path}


def evaluate(rows, references):
    if not rows: raise ValueError('No completed candles')
    result = {'as_of':iso(rows[-1][0]+BAR),'last_close':rows[-1][4], 'windows':[structure(rows,h) for h in (24,72)],'similarities':{},'rvol_24h_median':None,'range_pct':None,'upper_wick_pct':None,'extreme_rejection':None,'execution_eligible':False,'mode':'RESEARCH','version':VERSION}
    path = hourly_path(rows)
    if path is not None:
        for name, ref in references.items():
            comp=ref['log_path']; level=corr(path,comp); ret=corr([b-a for a,b in zip(path,path[1:])],[b-a for a,b in zip(comp,comp[1:])])
            result['similarities'][name]={'level_r':round(level,4) if level is not None else None,'return_r':round(ret,4) if ret is not None else None,'reference_anchor':ref['anchor_utc']}
    trailing=continuous(rows,865)
    if trailing:
        _,o,h,l,c,v=trailing[-1]; prev=trailing[:-1]
        med=st.median(r[5] for r in prev[-288:]); rng=100*(h/l-1); wick=100*(h-max(o,c))/(h-l) if h>l else 0
        result.update(rvol_24h_median=round(v/med,3) if med>0 else None,range_pct=round(rng,3),upper_wick_pct=round(wick,3),extreme_rejection=bool(v>max(r[5] for r in prev) and rng>max(100*(r[2]/r[3]-1) for r in prev) and wick>=50))
    return result
