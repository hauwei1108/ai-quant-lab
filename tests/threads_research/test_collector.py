import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import types
import unittest

from tools.threads_research.collector import clean_post, collect, UTC
class FilterTests(unittest.TestCase):
    def test_keeps_relevant_post(self):
        now=dt.datetime.now(UTC)
        row={'id':'1','username':'a','text':'台指期策略回測時應計入滑價與手續費。','timestamp':now.isoformat(),'permalink':'https://threads.net/p/1','has_replies':True}
        self.assertEqual(clean_post(row,now-dt.timedelta(days=1),now+dt.timedelta(days=1),'台指期')['id'],'1')
    def test_excludes_ad(self):
        now=dt.datetime.now(UTC)
        row={'id':'1','username':'a','text':'台指期策略保證獲利，私訊領訊號與回測。','timestamp':now.isoformat(),'permalink':'x'}
        self.assertIsNone(clean_post(row,now-dt.timedelta(days=1),now+dt.timedelta(days=1),'台指期'))

    def test_local_keyword_filter(self):
        now=dt.datetime.now(UTC)
        row={'id':'2','username':'a','text':'這是一篇回測方法的研究紀錄，包含交易成本。','timestamp':now.isoformat(),'permalink':'x'}
        self.assertIsNone(clean_post(row,now-dt.timedelta(days=1),now+dt.timedelta(days=1),'Shioaji'))

    def test_oos_alias(self):
        now=dt.datetime.now(UTC)
        row={'id':'3','username':'a','text':'Out-of-sample 測試要避免過度擬合，並保留交易成本。','timestamp':now.isoformat(),'permalink':'x'}
        self.assertEqual(clean_post(row,now-dt.timedelta(days=1),now+dt.timedelta(days=1),'OOS')['id'],'3')

    def test_collects_recent_pages_deduplicates_and_bounds_candidates(self):
        now = dt.datetime.now(UTC).replace(microsecond=0)
        row = lambda ident, text: {
            'id': ident, 'username': 'researcher', 'text': text,
            'timestamp': now.isoformat(), 'permalink': f'https://threads.net/p/{ident}',
            'has_replies': ident != '1',
        }
        pages = {
            None: {'data': [row('1', '台指期策略回測需要計入滑價與手續費。'), row('2', '台指期 OOS 測試要避免過度擬合。')], 'paging': {'cursors': {'after': 'c1'}}},
            'c1': {'data': [row('2', '台指期 OOS 測試要避免過度擬合。'), row('3', '台指期 Paper Trading 要記錄成交與風控。')], 'paging': {}},
        }
        calls = []

        def fake_fetch(path, params, token):
            calls.append((path, params, token))
            return pages[params.get('after')]

        args = types.SimpleNamespace(
            token_file=None, since=(now - dt.timedelta(days=1)).isoformat(),
            until=(now + dt.timedelta(days=1)).isoformat(), days=1,
            output=None, terms=['台指期'], max_pages=3, page_size=25,
            candidate_limit=2,
        )
        with tempfile.TemporaryDirectory() as temp:
            args.output = Path(temp)
            previous = os.environ.get('THREADS_ACCESS_TOKEN')
            os.environ['THREADS_ACCESS_TOKEN'] = 'unit-test-token'
            try:
                collect(args, fetch=fake_fetch)
            finally:
                if previous is None:
                    os.environ.pop('THREADS_ACCESS_TOKEN', None)
                else:
                    os.environ['THREADS_ACCESS_TOKEN'] = previous
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], '/keyword_search')
            self.assertEqual(calls[0][1]['search_type'], 'RECENT')
            self.assertEqual(calls[0][1]['search_mode'], 'KEYWORD')
            self.assertEqual(calls[1][1]['after'], 'c1')
            rows = json.loads('[' + ','.join(line.strip() for line in (args.output / 'llm_candidates.jsonl').read_text().splitlines()) + ']')
            self.assertEqual(len(rows), 2)
            self.assertEqual(set(rows[0]), {'id', 'username', 'text', 'timestamp', 'permalink', 'has_replies'})
            with sqlite3.connect(args.output / 'threads.sqlite3') as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM posts').fetchone()[0], 3)
if __name__=='__main__': unittest.main()
