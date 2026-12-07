import datetime as dt
import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('refresh',Path(__file__).resolve().parents[1]/'scripts/refresh_market.py')
refresh=importlib.util.module_from_spec(spec)
spec.loader.exec_module(refresh)

class ClosingDataTests(unittest.TestCase):
 def at(self,value):
  refresh.NOW=dt.datetime.fromisoformat(value)
  refresh.TODAY=refresh.NOW.date()

 def test_market_clocks_and_dst(self):
  self.at('2026-11-30T09:37:00+00:00')
  day=dt.date(2026,11,30)
  self.assertTrue(refresh.closed_session(day,'600111.SS',{}))
  self.assertTrue(refresh.closed_session(day,'LYC.AX',{}))
  self.assertFalse(refresh.closed_session(day,'MP',{}))
  self.assertFalse(refresh.closed_session(day,'KAP.IL',{}))
  for day,clock in [(dt.date(2026,11,30),'2026-11-30T21:15:00+00:00'),(dt.date(2026,6,1),'2026-06-01T20:15:00+00:00')]:
   self.at(clock)
   self.assertFalse(refresh.closed_session(day,'MP',{}))
   refresh.NOW+=dt.timedelta(minutes=20)
   self.assertTrue(refresh.closed_session(day,'MP',{}))

 def test_provider_late_close_and_holidays(self):
  self.at('2026-11-30T22:00:00+00:00')
  end=int(dt.datetime(2026,11,30,22,tzinfo=dt.timezone.utc).timestamp())
  self.assertFalse(refresh.closed_session(dt.date(2026,11,30),'MP',{'currentTradingPeriod':{'regular':{'end':end}}}))
  self.assertTrue(refresh.closed_session(dt.date(2026,11,27),'MP',{}))
  self.assertFalse(refresh.closed_session(dt.date(2026,12,1),'MP',{}))

 def test_dedup_returns_and_intraday_exclusion(self):
  self.at('2026-11-30T18:00:00+00:00') # US market open
  days=[dt.date(2026,10,20)+dt.timedelta(days=i) for i in range(39)]
  days=[d for d in days if d.weekday()<5]
  ts=[int(dt.datetime.combine(d,dt.time(14,30),dt.timezone.utc).timestamp()) for d in days]
  prices=list(range(100,100+len(ts)))
  ts+= [ts[-1]+60,int(dt.datetime(2026,11,30,15,tzinfo=dt.timezone.utc).timestamp())]
  prices+=[prices[-1],999]
  raw={'chart':{'result':[{'meta':{'currency':'USD','exchangeTimezoneName':'America/New_York'},'timestamp':ts,'indicators':{'quote':[{'close':prices}],'adjclose':[{'adjclose':prices}]}}]}}
  with patch.object(refresh,'get',return_value=json.dumps(raw)):
   _,q=refresh.calculate('MP','MP')
  self.assertEqual(q['date'],'2026-11-27')
  self.assertLess(q['close'],999)
  self.assertEqual(len(q['series']),len({r['date'] for r in q['series']}))
  a=q['series']
  self.assertAlmostEqual(q['change20d'],(a[-1]['adjusted']/a[-21]['adjusted']-1)*100,places=2)

 def test_source_failure_stays_missing(self):
  with patch.object(refresh,'get',side_effect=ValueError('network unavailable')):
   _,q=refresh.calculate('MP','MP')
  self.assertEqual(q['status'],'missing')
  self.assertNotIn('close',q)

class LatestQuoteTests(unittest.TestCase):
 at=ClosingDataTests.at
 def test_quote_does_not_turn_intraday_into_close(self):
  self.at('2026-12-07T15:30:00+00:00')
  days=[dt.date(2026,10,20)+dt.timedelta(days=i) for i in range(49)]
  days=[d for d in days if d.weekday()<5]
  ts=[int(dt.datetime.combine(d,dt.time(15),dt.timezone.utc).timestamp()) for d in days]
  prices=list(range(100,100+len(ts)));prices[-1]=999
  meta={'currency':'USD','exchangeTimezoneName':'America/New_York','regularMarketPrice':999,'regularMarketTime':int(refresh.NOW.timestamp())}
  raw={'chart':{'result':[{'meta':meta,'timestamp':ts,'indicators':{'quote':[{'close':prices}],'adjclose':[{'adjclose':prices}]}}]}}
  with patch.object(refresh,'get',return_value=json.dumps(raw)):
   _,q=refresh.calculate('MP','MP')
  self.assertEqual(q['latest']['price'],999)
  self.assertEqual(q['date'],'2026-12-04')
  self.assertLess(q['close'],999)

 def test_reject_undated_future_and_nonfinite_quotes(self):
  self.at('2026-12-07T15:30:00+00:00')
  for meta in [{'regularMarketPrice':12}, {'regularMarketPrice':float('nan'),'regularMarketTime':refresh.NOW.timestamp()}, {'regularMarketPrice':12,'regularMarketTime':refresh.NOW.timestamp()+3600}]:
   self.assertEqual(refresh.latest_quote(meta,'MP')['status'],'missing')

 def test_independent_quote_and_close_failure_retention(self):
  self.at('2026-12-07T15:30:00+00:00')
  old={'date':'2026-12-04','close':10,'status':'ok','latest':{'price':11,'time':'2026-12-04T20:00:00+00:00','status':'ok'}}
  current={'status':'missing','error':'No daily bars','latest':{'price':12,'time':'2026-12-07T15:25:00+00:00','status':'ok'}}
  merged=refresh.merge_previous(current,old)
  self.assertEqual(merged['close'],10);self.assertEqual(merged['latest']['price'],12)
  current={'status':'ok','date':'2026-12-07','close':12,'latest':{'status':'missing','error':'Missing time'}}
  merged=refresh.merge_previous(current,old)
  self.assertEqual(merged['close'],12);self.assertEqual(merged['latest']['time'],old['latest']['time'])
  self.assertIn('refreshError',merged['latest'])

if __name__=='__main__':unittest.main()
