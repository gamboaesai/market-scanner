"""Draw completed-candle evidence without a plotting dependency or exchange requests."""
from contextlib import closing
from datetime import datetime, timezone
import copy
import json
import math
import struct
import zlib
from pathlib import Path
import httpx
from app.notifications import monitor as m

DB = m.DATA / 'simmer/simmer.db'
WIDTH, HEIGHT = 960, 520
# Bitmap typeface: 5x7, rendered directly into the PNG.
FONT_ROWS = """
A 0e11111f111111
B 1e11111e11111e
C 0f10101010100f
D 1e11111111111e
E 1f10101e10101f
F 1f10101e101010
G 0f10101311110f
H 1111111f111111
I 1f04040404041f
J 0101010111110e
K 11121418141211
L 1010101010101f
M 111b1515111111
N 11191513111111
O 0e11111111110e
P 1e11111e101010
Q 0e11111115120d
R 1e11111e141211
S 0f10100e01011e
T 1f040404040404
U 1111111111110e
V 11111111110a04
W 11111115151b11
X 11110a040a1111
Y 11110a04040404
Z 1f01020408101f
0 0e11131519110e
1 040c040404040e
2 0e11010204081f
3 1e01010601011e
4 02060a121f0202
5 1f10101e01011e
6 0e10101e11110e
7 1f010204080808
8 0e11110e11110e
9 0e11110f01010e
- 0000001f000000
. 00000000000c0c
: 000c0c000c0c00
/ 01010204081010
+ 0004041f040400
% 11120204081311
| 04040404040404
? 0e110102040004
"""
FONT = {line.split()[0]: bytes.fromhex(line.split()[1]) for line in FONT_ROWS.strip().splitlines()}
BG=(11,16,24); GRID=(38,52,69); TEXT=(213,225,238); MUTED=(132,156,181)
GREEN=(36,192,167); RED=(232,104,117); GOLD=(243,201,106)


class Canvas:
    def __init__(self):
        self.data=bytearray(bytes(BG)*(WIDTH*HEIGHT))
    def rect(self,x0,y0,x1,y1,color):
        x0,x1=max(0,int(x0)),min(WIDTH-1,int(x1))
        y0,y1=max(0,int(y0)),min(HEIGHT-1,int(y1))
        if x1<x0 or y1<y0: return
        block=bytes(color)*(x1-x0+1)
        for y in range(y0,y1+1):
            i=3*(y*WIDTH+x0); self.data[i:i+len(block)]=block
    def text(self,x,y,s,color=TEXT,scale=2):
        for ch in str(s).upper():
            if ch!=' ':
                for r,b in enumerate(FONT.get(ch,FONT['?'])):
                    for c in range(5):
                        if b & (1<<(4-c)):
                            self.rect(x+c*scale,y+r*scale,x+(c+1)*scale-1,y+(r+1)*scale-1,color)
            x+=6*scale
    def png(self):
        def chunk(kind, raw):
            return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw)&0xffffffff)
        rows=b''.join(b'\x00'+self.data[y*WIDTH*3:(y+1)*WIDTH*3] for y in range(HEIGHT))
        return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',WIDTH,HEIGHT,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(rows,6))+chunk(b'IEND',b'')


def get_candles(symbol,hours,as_of,path=DB):
    if not m.valid_symbol(symbol) or hours not in (24,72):
        raise ValueError('Invalid market')
    end=int(m.timestamp(as_of).timestamp())
    if end%300: raise ValueError('Not an exact candle close')
    start=end-hours*3600
    with closing(m.readonly(path)) as db:
        db.execute('PRAGMA query_only=ON')
        rows=db.execute('SELECT t,o,h,l,c,v FROM candles WHERE symbol=? AND t>=? AND t<? ORDER BY t',(symbol,start,end)).fetchall()
    if len(rows)!=hours*12: raise ValueError('Incomplete chart window')
    result=[]
    for i,r in enumerate(rows):
        t,o,h,l,c,v=tuple(r)
        if t!=start+i*300 or not all(math.isfinite(n) for n in (o,h,l,c,v)) or min(o,h,l,c)<=0 or v<0 or not l<=min(o,c)<=max(o,c)<=h:
            raise ValueError('Invalid or missing candle')
        result.append((t,o,h,l,c,v))
    return result


def render(symbol,hours,as_of,stage,rows):
    # Display 5m for 24h, aggregate 15m for 72h to make the candle bodies legible.
    step=1 if hours==24 else 3
    bars=[]
    for i in range(0,len(rows),step):
        group=rows[i:i+step]
        bars.append((group[0][0],group[0][1],max(r[2] for r in group),min(r[3] for r in group),group[-1][4],sum(r[5] for r in group)))
    cv=Canvas()
    cv.text(20,15,'LIMITLESS / SIMMER',GOLD,2)
    cv.text(20,39,f'{symbol}  |  {hours}H  |  {stage.replace("_","-")}',TEXT,2)
    cv.text(20,64,f'COMPLETED THROUGH {m.timestamp(as_of).strftime("%Y-%m-%d %H:%M")} UTC',MUTED,1)
    left,right,top,bottom=20,817,91,356
    lo=min(r[3] for r in bars); hi=max(r[2] for r in bars)
    span=max(hi-lo,hi*.002,1e-15); lo=max(0,lo-span*.06); hi+=span*.06
    def y(p): return round(bottom-(p-lo)/(hi-lo)*(bottom-top))
    for i in range(5):
        p=lo+(hi-lo)*i/4; yy=y(p)
        cv.rect(left,yy,right,yy,GRID)
        cv.text(right+10,yy-4,f'{p:.7g}',MUTED,1)
    vmax=max(r[5] for r in bars) or 1
    gap=(right-left)/len(bars); body=max(1,round(gap*.70))
    for i,(_,o,h,l,c,v) in enumerate(bars):
        x=round(left+(i+.5)*gap); color=GREEN if c>=o else RED
        cv.rect(x,y(h),x,y(l),color)
        cv.rect(x-(body-1)//2,min(y(o),y(c)),x+body//2,max(y(o),y(c)),color)
        volume_height=round(65*v/vmax)
        if volume_height: cv.rect(x-(body-1)//2,438-volume_height,x+body//2,438,color)
    cv.rect(left,438,right,438,GRID)
    for i in range(5):
        ix=min(len(bars)-1,round(i*(len(bars)-1)/4))
        x=round(left+(ix+.5)*gap)
        label=datetime.fromtimestamp(bars[ix][0],timezone.utc).strftime('%m-%d %H:%M')
        cv.text(max(left,min(x-34,right-66)),449,label,MUTED,1)
    last=bars[-1][4]
    cv.text(20,472,f'{5*step}M CANDLES  |  LAST {last:.8g} USDT',TEXT,2)
    cv.text(20,502,'BLOFIN PUBLIC MARKET DATA  |  RESEARCH ONLY  |  NOT A FORECAST',MUTED,1)
    return cv.png()


def chart_for(row,path=DB):
    # The queued event time determines both the display cutoff and history window.
    # Stage title comes from the original alert, not the current market.
    symbol,hours,stamp=row['symbol'],row['hours'],row['observed_at']
    stage=row['kind']
    return render(symbol,hours,stamp,stage,get_candles(symbol,hours,stamp,path))


def send_with_charts(channel,payload,batch,*,path=DB,post=None):
    from app.notifications.discord import load_webhook,send_notification
    files=[]; data=copy.deepcopy(payload)
    for i,row in enumerate(batch):
        try:
            png=chart_for(row,path)
            name=f'{row["symbol"]}-{row["hours"]}H-{i+1}.png'
            files.append((f'files[{len(files)}]',(name,png,'image/png')))
        except Exception as exc:
            # Skip missing or invalid charts. Never log credentials or provider bodies.
            print('SIMMER chart unavailable:',type(exc).__name__,flush=True)
    if not files:
        return send_notification(channel,payload)
    if isinstance(data.get('embeds'),list) and data['embeds']:
        data['embeds'][0]['image']={'url':'attachment://'+files[0][1][0]}
    data['attachments']=[{'id':i,'filename':f[1][0]} for i,f in enumerate(files)]
    data['allowed_mentions']={'parse':[]}
    try:
        url=load_webhook(channel)
        response=(post or httpx.post)(url,data={'payload_json':json.dumps(data)},files=files,timeout=15,follow_redirects=False)
        return (response.status_code in (200,204),'Delivered' if response.status_code in (200,204) else f'Discord HTTP {response.status_code}')
    except (httpx.HTTPError,OSError,ValueError):
        return False,'Unconfirmed'
    # Never resend as text after an ambiguous upload attempt.


def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--preview',action='store_true',required=True)
    p.add_argument('--out',type=Path,default=Path.home()/'SIMMER-chart-preview.png')
    args=p.parse_args()
    from app.notifications import simmer_alerts as s
    fresh=s.load(m.now_utc())
    if not fresh: raise SystemExit('No fresh watch observations.')
    row=next((r for r in fresh if r['stage']=='SIMMER'),fresh[0])
    png=chart_for({'symbol':row['symbol'],'hours':row['hours'],'observed_at':row['when'].isoformat(),'kind':row['stage']})
    args.out.write_bytes(png)
    print('Saved local chart:',args.out,'| no Discord message sent')


if __name__=='__main__': main()
