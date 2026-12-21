import importlib.util
import json
from collections import Counter
from pathlib import Path
import tempfile
import unittest

source = Path(__file__).with_name('minipc-v3-receipt-archive.py')
if not source.exists():
    source = Path(__file__).resolve().parents[1] / 'tools' / 'minipc-v3-receipt-archive.py'
spec = importlib.util.spec_from_file_location('v3_archive',source)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.Counter = Counter
m.json = json

original={'event_id':'a'*64,'content_sha256':'b'*64}
raw=json.dumps(original)

class Rows:
    def __init__(self, rows): self.rows=rows
    def fetchone(self): return self.rows[0]
    def fetchall(self): return self.rows

class Conn:
    def __init__(self, ready=True, mismatch=False):
        self.ready=ready; self.done=False; self.mismatch=mismatch; self.rollbacks=0
        self.calls=[]
    def transaction(self):
        class T:
            def __enter__(self2): pass
            def __exit__(self2,typ,*a):
                if typ: self.rollbacks+=1
        return T()
    def execute(self,q,args=None):
        self.calls.append(q)
        if 'has_table_privilege' in q: return Rows([(self.ready,)])
        if q.startswith('SELECT row_to_json'): return Rows([] if self.done else [(raw,)])
        if 'UPDATE public.v3_paper_event_receipts' in q:
            assert "'archive_sha256',%s::text," in q
            assert 'row_to_json(t)::text=a.raw' in q
            assert args[1]==[raw]
            self.done=True
            return Rows([] if self.mismatch else [(original['event_id'],original['content_sha256'])])
        raise AssertionError(q)

class TestArchive(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        a,b=(Path(self.tmp.name)/s for s in ('a','b'))
        a.mkdir(); b.mkdir(); m.TARGETS=(a,b)
        self.archived=[]
        def archive(rows, **kwargs):
            self.archived.append((rows,kwargs))
            return 'v3-receipts-v1-'+('f'*64)+'.jsonl.gz'
        m.archive=archive
    def tearDown(self): self.tmp.cleanup()
    def test_gate(self):
        c=Conn(ready=False); m.v3_daily_archive(c)
        self.assertEqual(len(c.calls),1); self.assertFalse(self.archived)
    def test_archive_before_exact_marker(self):
        c=Conn(); m.v3_daily_archive(c,2)
        self.assertTrue(c.done)
        self.assertEqual(c.rollbacks,0); self.assertEqual(self.archived[0][0],[raw])
        self.assertEqual(len(self.archived[0][1]['targets']),2)
    def test_mismatch_rolls_back(self):
        c=Conn(mismatch=True)
        with self.assertRaisesRegex(RuntimeError,'EXACT_TRANSITION_ROLLBACK'): m.v3_daily_archive(c,2)
        self.assertEqual(c.rollbacks,1)
    def test_archive_failure_no_update(self):
        def fail(*args,**kwargs): raise RuntimeError('archive failure')
        m.archive=fail
        c=Conn()
        with self.assertRaisesRegex(RuntimeError,'archive failure'): m.v3_daily_archive(c,2)
        self.assertFalse(c.done)

if __name__=='__main__': unittest.main()
