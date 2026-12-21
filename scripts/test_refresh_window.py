import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch

import refresh_window as r
import treasury
import weekly_overlay
import weekly_snapshot

MON=dt.date(2026,12,14)
FRI=dt.date(2026,12,11)
FROZEN_DEC14=treasury.ROOT/'snapshots'/'2026-12-14.json'
TREASURY_FIXTURE_FILES=('2026-11-13.json','2026-11-20.json','2026-11-27.json','2026-12-04.json','2026-12-11.json')

def instant(s):
    return dt.datetime.fromisoformat(s.replace('Z','+00:00'))

class RefreshWindow(unittest.TestCase):
    def test_on_time_monday(self):
        start='2026-12-14T12:30:00Z'
        now=instant('2026-12-14T12:35:00Z')
        self.assertEqual(r.monday_for_publish(now, r.MONDAY_CRON, start), MON)
        self.assertEqual(r.monday_for_publish(now), MON)
        self.assertEqual(r.last_completed_friday(MON), FRI)

    def test_delayed_tuesday(self):
        start='2026-12-15T10:14:13Z'
        now=instant('2026-12-15T10:14:25Z')
        self.assertEqual(r.monday_for_publish(now,r.MONDAY_CRON,start), MON)
        doc=json.loads(FROZEN_DEC14.read_text())['data']
        snap=weekly_snapshot.create(doc,None,now.astimezone(r.TZ),'monday','fixture',snapshot_date=MON)
        self.assertEqual(snap['snapshot_date'],'2026-12-14')
        self.assertEqual(snap['captured_at'],'2026-12-15T02:14:25-08:00')

    def test_out_of_window(self):
        for now,start,cron in [
            ('2026-12-16T10:14:25Z','2026-12-15T10:14:13Z',r.MONDAY_CRON),
            ('2026-12-16T10:14:25Z','2026-12-16T10:14:13Z',r.MONDAY_CRON),
            ('2026-12-15T10:14:25Z','2026-12-08T10:14:13Z',r.MONDAY_CRON),
            ('2026-12-15T10:14:25Z','2026-12-15T10:14:26Z',r.MONDAY_CRON),
            ('2026-12-15T10:14:25Z','2026-12-15T10:14:13Z','0 1 * * 1'),
        ]:
            with self.subTest(now=now,start=start,cron=cron), self.assertRaises(ValueError):
                r.monday_for_publish(instant(now),cron,start)

    def test_manual_tuesday_rejected(self):
        with self.assertRaises(ValueError):r.monday_for_publish(instant('2026-12-15T10:14:25Z'))

    def test_preexisting_and_newer_vintage(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); target=d/'2026-12-14.json'
            self.assertTrue(r.can_freeze(d,target))
            target.write_text('do not replace')
            self.assertFalse(r.can_freeze(d,target))
            self.assertEqual(target.read_text(),'do not replace')
            target.unlink(); (d/'2026-12-21.json').touch()
            with self.assertRaises(ValueError):r.can_freeze(d,target)

    def test_native_identity(self):
        stamp='2026-12-15T10:14:13Z'
        env={'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'schedule','REFRESH_CRON':r.MONDAY_CRON,'GITHUB_RUN_ID':'49516290536','GITHUB_SHA':'fixture'}
        row={'id':49516290536,'event':'schedule','path':'.github/workflows/refresh.yml','head_branch':'main','head_sha':'fixture','created_at':stamp}
        import io
        with patch.object(r.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps(row).encode())):
            self.assertEqual(r.scheduled_identity(env),(r.MONDAY_CRON,stamp))
        with patch.object(r.urllib.request,'urlopen',return_value=io.BytesIO(json.dumps({**row,'event':'workflow_dispatch'}).encode())), self.assertRaises(ValueError):
            r.scheduled_identity(env)
        with self.assertRaises(ValueError):r.scheduled_identity({**env,'GITHUB_EVENT_NAME':'workflow_dispatch'})

    def test_completed_week_cutoff(self):
        doc=json.loads(FROZEN_DEC14.read_text())['data']
        with patch.object(weekly_overlay,'wgc_weekly_gold',return_value=[('2026-12-11',3759.29),('2026-12-18',9999)]), patch.object(weekly_overlay,'PRICE_ROWS',{}), patch.object(weekly_overlay,'RATE_ROWS',{'ust10':('fixture',lambda:[('2026-12-11',4.2),('2026-12-16',9.9)])}):
            weekly_overlay.apply(doc,log=lambda x:None,completed_through=FRI)
        rows={p['id']:p for p in doc['items']+doc.get('more',[])}
        self.assertEqual(rows['gold']['points'][-1][0],'2026-12-11')
        self.assertEqual(rows['ust10']['points'][-1][0],'2026-12-11')
        # The clock is fixed to Dec 15, so limit this test to its historical input vintage.
        # Production still reads and validates the actual input directory.
        with tempfile.TemporaryDirectory() as td:
            for name in TREASURY_FIXTURE_FILES:
                copyfile(treasury.ROOT/'inputs'/'treasury'/name, Path(td)/name)
            treasury.apply(doc,log=lambda x:None,now=instant('2026-12-15T10:14:25Z'),
                           inputs_dir=td,completed_through=FRI)
        rows={p['id']:p for p in doc['more_v3']}
        for id,q in [('zn',106.321875),('zb',107.05)]:
            self.assertEqual([p[0] for p in rows[id]['points']],['2026-11-13','2026-11-20','2026-12-04','2026-12-11'])
            self.assertEqual(rows[id]['quote_per_100_face'],q)
            self.assertEqual(rows[id]['goldusd'],3759.3)
            self.assertIn('stored model and Treasury gold seed have no matching weekly value',rows[id]['note'])
            self.assertIn('five daily observations for that week, averaging $3,594.16',rows[id]['note'])
            self.assertIn('without a matching weekly gold value in the stored model or Treasury gold seed',rows[id]['freq'])
            self.assertNotIn('2026-11-27', [p[0] for p in rows[id]['points']])
