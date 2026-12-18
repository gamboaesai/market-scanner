"""Single-worker, bounded, research-only on-demand SIMMER analysis."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Lock
import json
import time
import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from . import collector
from .engine import BAR, evaluate, iso, parse_ts

router = APIRouter()
_lock = Lock()
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='simmer-research')
_jobs = OrderedDict()
_active = None
_last_finish = 0.0
_cache_size = 32

class MarketRequest(BaseModel):
    symbol: str


def normalize(symbol):
    symbol = symbol.strip().upper()
    if not collector.SYMBOL.fullmatch(symbol):
        raise HTTPException(422, 'Invalid USDT instrument; use SYMBOL-USDT')
    return symbol


def timestamp(value):
    if value in (None, ''):
        return None
    try:
        ms = int(value)
        return iso(ms / 1000) if ms > 0 else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def instrument_info(row):
    return {'state':row.get('state'), 'api_permission':row.get('apiPermission'),
            'asset_class':row.get('assetClass'), 'listed_at':timestamp(row.get('listTime')),
            'scheduled_offline_at':timestamp(row.get('offTime')),
            'observed_at':iso(time.time()), 'instrument_type':row.get('instType'),
            'contract_type':row.get('contractType'), 'quote_currency':row.get('quoteCurrency')}


def base(symbol, status, **fields):
    return {'symbol':symbol,'status':status,'mode':'RESEARCH','execution_eligible':False,**fields}


def collect_market(symbol):
    with httpx.Client(timeout=8, follow_redirects=False) as client:
        matches = [r for r in collector.public(client,'/api/v1/market/instruments',{'instId':symbol}) if r.get('instId')==symbol]
        if not matches:
            return base(symbol,'NOT_LISTED')
        if len(matches)!=1:
            raise ValueError('Ambiguous instrument record')
        row=matches[0]; instrument=instrument_info(row)
        if row.get('state')!='live':
            return base(symbol,'NOT_LIVE',instrument=instrument)
        if row.get('instType')!='SWAP' or row.get('contractType')!='linear' or row.get('quoteCurrency')!='USDT':
            return base(symbol,'UNSUPPORTED',instrument=instrument)
        # Reduce-only instruments may be researched; metadata is never execution authorization.
        now=int(time.time()); end=now//BAR*BAR
        if now-end<20: end-=BAR
        if instrument['scheduled_offline_at'] and parse_ts(instrument['scheduled_offline_at'])<=now:
            return base(symbol,'OFFLINE_TIME_REACHED',instrument=instrument)
        with closing(collector.connect()) as db:
            rows=collector.candles(client,db,symbol,end)
            if not rows:
                return base(symbol,'NO_COMPLETED_CANDLES',instrument=instrument)
            result={'symbol':symbol,**evaluate(rows,collector.refs()),'covered_bars':len(rows),'fresh':True}
            # Use the existing research observation key; do not rewrite automatic results or edit execution databases.
            with db:
                db.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?,?)',
                    (symbol,result['as_of'],result['version'],json.dumps(result,allow_nan=False)))
        status='READY' if len(rows)>=865 else 'PARTIAL_HISTORY'
        return base(symbol,status,instrument=instrument,result=result)


def _worker(symbol):
    global _active,_last_finish
    try:
        result=collect_market(symbol)
    except httpx.HTTPStatusError as exc:
        result=base(symbol,'RATE_LIMITED' if exc.response.status_code==429 else 'PROVIDER_ERROR')
    except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, IndexError):
        result=base(symbol,'UNAVAILABLE')
    except Exception:
        # Do not expose provider payloads, local paths or credentials via HTTP.
        result=base(symbol,'COLLECTION_ERROR')
    with _lock:
        _jobs[symbol]=(time.monotonic(),result)
        _jobs.move_to_end(symbol)
        while len(_jobs)>_cache_size: _jobs.popitem(last=False)
        _active=None
        _last_finish=time.monotonic()


def _status(symbol):
    if _active==symbol:
        return base(symbol,'COLLECTING')
    saved=_jobs.get(symbol)
    if saved is None:
        return base(symbol,'IDLE')
    when,result=saved
    if time.monotonic()-when>900:
        return base(symbol,'STALE')
    data=result.get('result')
    if data and not -5<=time.time()-parse_ts(data['as_of'])<=900:
        return base(symbol,'STALE',instrument=result.get('instrument'))
    return result


@router.get('/api/simmer/market')
def market_status(symbol: str):
    symbol=normalize(symbol)
    with _lock:
        return _status(symbol)


@router.post('/api/simmer/market')
def start_market(request: MarketRequest):
    global _active
    symbol=normalize(request.symbol)
    with _lock:
        if _active==symbol:
            return base(symbol,'COLLECTING')
        cached=_jobs.get(symbol)
        if cached is not None:
            age=time.monotonic()-cached[0]
            response=_status(symbol)
            if response['status'] in ('READY','PARTIAL_HISTORY') and age<120:
                return response
            if response['status'] not in ('READY','PARTIAL_HISTORY','STALE') and age<30:
                return response
        if _active is not None:
            return base(symbol,'BUSY')
        if _last_finish and time.monotonic()-_last_finish<5:
            return base(symbol,'COOLDOWN')
        _active=symbol
        try:
            _executor.submit(_worker,symbol)
        except RuntimeError:
            _active=None
            return base(symbol,'UNAVAILABLE')
        return base(symbol,'COLLECTING')
