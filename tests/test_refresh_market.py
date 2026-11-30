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

if __name__=='__main__':unittest.main()
