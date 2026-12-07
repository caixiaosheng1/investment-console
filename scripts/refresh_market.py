"""Fetch timestamped regular-session quotes and completed daily trend snapshots. Run from repository root. Never invent missing prices."""
import argparse,concurrent.futures,csv,datetime as dt,io,json,math,pathlib,re,subprocess,statistics,urllib.parse
from zoneinfo import ZoneInfo
ROOT=pathlib.Path(__file__).resolve().parent.parent
NOW=dt.datetime.now(dt.timezone.utc)
TODAY=NOW.date() # quote cutoff only; never advances the research edition
MAPPING={'600111':'600111.SS','600259':'600259.SS','000831':'000831.SZ','600392':'600392.SS','600549':'600549.SS','300748 / 06680':'300748.SZ','000970':'000970.SZ','300224':'300224.SZ','600366':'600366.SS','000795':'000795.SZ','002645':'002645.SZ','LYC':'LYC.AX','MP':'MP','NEO':'NEO.TO','ILU':'ILU.AX','UUUU / EFR':'UUUU','USAR':'USAR','ARA':'ARA.TO','600547':'600547.SS','600938':'600938.SS'}
MAPPING.update({'NG':'NG','SSMR':'SSMR','SIND':'SIND','DPM':'DPM.TO','WRLG':'WRLG.V','FNV':'FNV','FCX': 'FCX', 'CCJ / CCO': 'CCJ', 'KAP': 'KAP.IL', 'ALB': 'ALB', 'PLS': 'PLS.AX', 'SQM': 'SQM'})
def get(url):
 r=subprocess.run(['curl','-sS','-L','--fail','--retry','2','--retry-delay','3','--max-time','30','-A','Mozilla/5.0',url],capture_output=True,text=True)
 if r.returncode:raise ValueError(r.stderr.strip()[-180:])
 return r.stdout

def closed_session(date, sym, meta):
 """Reject intraday bars; local exchange clocks handle DST and cross-market runs."""
 zone, hour, minute = ('America/New_York',16,30)
 for suffix, values in {'.SS':('Asia/Shanghai',15,30),'.SZ':('Asia/Shanghai',15,30),'.AX':('Australia/Sydney',17,0),'.TO':('America/Toronto',16,30),'.V':('America/Toronto',16,30),'.IL':('Europe/London',17,0)}.items():
  if sym.endswith(suffix):zone,hour,minute=values;break
 local=NOW.astimezone(ZoneInfo(zone))
 if date<local.date():return True
 if date>local.date() or date.weekday()>=5:return False
 if local.time()<dt.time(hour,minute):return False
 period=meta.get('currentTradingPeriod',{}).get('regular',{})
 end=period.get('end')
 if end and dt.datetime.fromtimestamp(end,ZoneInfo(zone)).date()==date:
  return NOW>=dt.datetime.fromtimestamp(end,dt.timezone.utc)+dt.timedelta(minutes=30)
 return True

def latest_quote(meta, sym):
 """A provider regular-session quote, never a fabricated or undated live price."""
 try:
  price=meta.get('regularMarketPrice'); stamp=meta.get('regularMarketTime')
  if isinstance(price,bool) or not isinstance(price,(int,float)) or not math.isfinite(price) or price<=0:raise ValueError('Invalid latest price')
  if isinstance(stamp,bool) or not isinstance(stamp,(int,float)) or not math.isfinite(stamp) or stamp<=0:raise ValueError('Missing quote timestamp')
  time=dt.datetime.fromtimestamp(stamp,dt.timezone.utc)
  if time>NOW+dt.timedelta(minutes=5) or time.date()>TODAY:raise ValueError('Future quote timestamp')
  period=meta.get('currentTradingPeriod',{}).get('regular',{})
  start,end=period.get('start'),period.get('end')
  session='regular' if start and end and start<=NOW.timestamp()<end else 'outside_regular' if start and end else 'unknown'
  return {'price':price,'time':time.isoformat(),'fetchedAt':NOW.isoformat(),'currency':meta.get('currency',''),'sessionAtFetch':session,'status':'ok','source':'Yahoo Finance 常规交易时段报价','quoteUrl':'https://finance.yahoo.com/quote/'+urllib.parse.quote(sym)+'/','delayNote':'数据源可能延迟；不含盘前盘后，每4小时抓取一次。'}
 except (ValueError,TypeError,OverflowError,OSError) as e:return {'status':'missing','error':str(e)}

def merge_previous(current,old):
 """Retain older successful values separately for quotes and closing trends."""
 merged=current.copy()
 if old.get('date') and old['date']<=str(TODAY) and (current['status']=='missing' or current.get('date','')<old['date']):
  merged={**old,'latest':current.get('latest',{'status':'missing'}),'refreshError':current.get('error','Source returned older daily data'),'status':'stale' if (TODAY-dt.date.fromisoformat(old['date'])).days>7 else 'ok'}
 new=current.get('latest',{'status':'missing'}); prior=old.get('latest',{})
 if prior.get('time') and (new.get('status')=='missing' or new.get('time','')<prior['time']) and dt.datetime.fromisoformat(prior['time']).date()<=TODAY:
  merged['latest']={**prior,'refreshError':new.get('error','Source returned an older quote'),'lastAttemptAt':NOW.isoformat()}
 return merged

def calculate(code,sym):
 url='https://query2.finance.yahoo.com/v8/finance/chart/'+urllib.parse.quote(sym)+'?range=3mo&interval=1d'
 try:
  try:raw=get(url)
  except ValueError:raw=get(url.replace('query2.','query1.'))
  d=json.loads(raw)['chart']['result'][0]
 except Exception as e:return code,{'symbol':sym,'status':'missing','error':str(e),'latest':{'status':'missing','error':str(e)},'quoteUrl':'https://finance.yahoo.com/quote/'+urllib.parse.quote(sym)+'/'}
 latest=latest_quote(d.get('meta',{}),sym)
 try:
  q=d['indicators']['quote'][0];adj=d['indicators'].get('adjclose',[{}])[0].get('adjclose',q['close'])
  rows=[]
  tz=ZoneInfo(d['meta']['exchangeTimezoneName']) if d['meta'].get('exchangeTimezoneName') else dt.timezone(dt.timedelta(seconds=d['meta'].get('gmtoffset',0)))
  for i,t in enumerate(d['timestamp']):
   if q['close'][i] is None or adj[i] is None:continue
   date=dt.datetime.fromtimestamp(t,tz).date()
   if date>TODAY or not closed_session(date,sym,d['meta']):continue
   if not all(math.isfinite(v) and v>0 for v in [q['close'][i],adj[i]]):continue
   rows.append({'date':str(date),'close':q['close'][i],'adjusted':adj[i]})
  rows=sorted({x['date']:x for x in rows}.values(),key=lambda x:x['date'])
  if len(rows)<21:raise ValueError('少于21个有效日线样本')
  prices=[r['adjusted'] for r in rows];last=prices[-1];ma20=sum(prices[-20:])/20;r20=(last/prices[-21]-1)*100
  trend='上涨' if r20>=5 and last>ma20 else '下跌' if r20<=-5 and last<ma20 else '震荡'
  ret=[math.log(prices[i]/prices[i-1]) for i in range(len(prices)-20,len(prices))]
  result={'latest':latest,'symbol':sym,'currency':d['meta']['currency'],'date':rows[-1]['date'],'close':round(rows[-1]['close'],4),'change1d':round((last/prices[-2]-1)*100,2),'change5d':round((last/prices[-6]-1)*100,2),'change20d':round(r20,2),'ma20':round(ma20,4),'fromMA20':round((last/ma20-1)*100,2),'drawdown20':round((last/max(prices[-20:])-1)*100,2),'volatility20':round(statistics.stdev(ret)*math.sqrt(252)*100,2),'trend':trend,'series':rows[-40:],'source':'Yahoo Finance 日线','sourceUrl':url,'quoteUrl':'https://finance.yahoo.com/quote/'+urllib.parse.quote(sym)+'/history/','basis':'收盘价为原始价格；收益、MA20、回撤和波动率使用调整收盘价，非盘中报价。','status':'ok'}
  if (TODAY-dt.date.fromisoformat(result['date'])).days>7:result['status']='stale'
  return code,result
 except Exception as e:return code,{'latest':latest,'symbol':sym,'status':'missing','error':str(e),'quoteUrl':'https://finance.yahoo.com/quote/'+urllib.parse.quote(sym)+'/history/'}

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--as-of',default=str(TODAY),help='Quote cutoff YYYY-MM-DD (default: current UTC date)');args=parser.parse_args();TODAY=dt.date.fromisoformat(args.as_of)
 previous_path=ROOT/'market-data.json'
 previous=json.loads(previous_path.read_text()) if previous_path.exists() else {}
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:stocks=dict(pool.map(lambda p:calculate(*p),MAPPING.items()))
 try:
  rows=list(csv.DictReader(io.StringIO(get('https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv'))))
  rows=[r for r in rows if dt.datetime.strptime(r['DATE'],'%m/%d/%Y').date()<=TODAY]
  last,prev=rows[-1],rows[-2]
  vix={'date':str(dt.datetime.strptime(last['DATE'],'%m/%d/%Y').date()),'close':float(last['CLOSE']),'changePoints':round(float(last['CLOSE'])-float(prev['CLOSE']),2),'source':'Cboe官方历史日线','url':'https://www.cboe.com/tradable-products/vix/','csvUrl':'https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv','status':'ok'}
 except Exception as e:vix={'status':'missing','error':str(e)}
 successful=sum(q['status']!='missing' or q.get('latest',{}).get('status')=='ok' for q in stocks.values())
 if not successful:raise SystemExit('All equity sources failed; keep the published snapshot unchanged')
 stocks={code:merge_previous(q,previous.get('stocks',{}).get(code,{})) for code,q in stocks.items()}
 if vix['status']=='missing' and previous.get('vix',{}).get('date'):
  vix={**previous['vix'],'refreshError':vix.get('error')}
 if vix.get('date') and (TODAY-dt.date.fromisoformat(vix['date'])).days>7:vix['status']='stale'
 if stocks==previous.get('stocks') and vix==previous.get('vix'):
  print('No changed quotes or daily data; no publication needed');raise SystemExit(0)
 result={'edition':str(TODAY),'retrievedAt':NOW.isoformat(),'quoteIntervalHours':4,'stocks':stocks,'vix':vix}
 (ROOT/'market-data.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
 p=ROOT/'index.html';s=p.read_text()
 s,count=re.subn(r'/\* MARKET_START \*/.*?/\* MARKET_END \*/',lambda _: '/* MARKET_START */\nconst marketSnapshot='+json.dumps(result,ensure_ascii=False)+';\n/* MARKET_END */',s,flags=re.S)
 if count!=1:raise SystemExit('Expected exactly one embedded snapshot; refusing publication')
 p.write_text(s)
 print('Coverage:',sum(x['status']=='ok' for x in stocks.values()),'/',len(stocks))
 for k,v in stocks.items():print(k,v.get('date'),v.get('close'),v.get('trend'),v.get('error',''))
 print('VIX',vix)
