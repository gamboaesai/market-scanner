"""Local read-only snapshots, no provider calls from HTTP handlers."""
import json
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from .collector import DATA, SYMBOL

router=APIRouter()


def age(ts):
    return (datetime.now(timezone.utc)-datetime.fromisoformat(ts)).total_seconds()


def read(name):
    try:
        return json.loads((DATA/name).read_text())
    except (OSError,ValueError):
        return None


@router.get('/api/simmer/watch')
def watch():
    data=read('watch.json')
    if data is None: return {'mode':'RESEARCH','status':'WAITING','markets':[],'errors':[],'execution_eligible':False}
    data['status']='CURRENT' if -5<=age(data['updated_at'])<=900 else 'STALE'
    for item in data['markets']:
        item['fresh']= -5<=age(item['as_of'])<=900 and data['status']=='CURRENT'
    return data


@router.get('/api/simmer/dex')
def dex(symbol:str):
    symbol=symbol.strip().upper()
    if not SYMBOL.fullmatch(symbol): raise HTTPException(422,'Invalid market symbol')
    base={'provider':'DEXSCREENER','symbol':symbol,'mode':'RESEARCH','execution_eligible':False,'exchange_verified':False,'pools':[],'pool_count':0,'screen_passed':0,'source_partial':False}
    data=read('dex.json')
    if data is None: return {**base,'status':'WAITING'}
    updated=data['updated_at']; fresh=-5<=age(updated)<=300
    base.update(updated_at=updated,source_partial=bool(data['errors']))
    if not fresh: return {**base,'status':'STALE'}
    if symbol not in data['listed_markets']: return {**base,'status':'NOT_LISTED'}
    item=data['markets'].get(symbol)
    if item is None: return {**base,'status':'NO_REFERENCE' if not data['errors'] else 'PARTIAL_NO_REFERENCE'}
    pools=[p for p in item['pools'] if -5<=age(p['observed_at'])<=300]
    status='REFERENCE_MATCHED' if pools else ('PARTIAL' if item['errors'] else 'NO_POOL')
    if pools and item['errors']: status='PARTIAL_REFERENCE'
    return {**base,'status':status,'pools':pools,'pool_count':len(pools),'screen_passed':sum(not p['quality_flags'] for p in pools)}

from .ondemand import router as market_router
router.include_router(market_router)
