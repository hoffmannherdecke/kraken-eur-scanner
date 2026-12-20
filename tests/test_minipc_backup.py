import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch

source = Path(__file__).with_name('minipc-backup.py')
if not source.exists():
    source = Path(__file__).resolve().parents[1] / 'tools' / 'minipc-backup.py'
spec = importlib.util.spec_from_file_location('backup',source)
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)

class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state, self.local, self.mirror = (self.root / p for p in ('State','Backup','Mistral'))
        for p in (self.state,self.local,self.mirror): p.mkdir()
    def tearDown(self): self.tmp.cleanup()
    def pair(self, name, data=b'archive'):
        a, c = self.local / name,self.mirror / name
        for f in (a,c): f.write_bytes(data)
        proof=json.dumps({'kind':'MINIPC_STATE_BACKUP_VERIFIED_V1','archive':name,'file_count':1,'archive_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'dual_verified':True,'local_mtime_ns':str(a.stat().st_mtime_ns),'mirror_mtime_ns':str(c.stat().st_mtime_ns)},sort_keys=True).encode()
        for f in (a,c): b.publish_receipt(f,proof)
        return a,c
    def test_exact_lock_exclusion_and_dual_receipts(self):
        (self.state / '.v3-existing-owner-cycle.lock').write_bytes(b'\0')
        (self.state / 'required.lock').write_bytes(b'important')
        (self.state / 'accounting.json').write_bytes(b'{"ok":true}')
        a,c = b.create(self.state,self.local,self.mirror,0,14,fixture_same_volume=True)
        self.assertEqual(b.verify(a),2)
        self.assertEqual(b.sha_file(a),b.sha_file(c))
        self.assertIsNotNone(b.read_verified_pair(a,self.mirror))
        self.assertTrue((self.state / '.v3-existing-owner-cycle.lock').exists())
        with zipfile.ZipFile(a) as z:
            self.assertEqual(z.read('State/required.lock'),b'important')
            self.assertEqual(json.loads(z.read('manifest.json'))['excluded_runtime_locks'],['.v3-existing-owner-cycle.lock'])
    def test_hold_for_unknown_lock_contents(self):
        (self.state / '.v3-existing-owner-cycle.lock').write_bytes(b'not a sentinel')
        with self.assertRaisesRegex(RuntimeError,'UNEXPECTED_SIZE'):
            b.create(self.state,self.local,self.mirror,0,fixture_same_volume=True)
        self.assertFalse(list(self.local.iterdir()))
    def test_same_size_changed_archive_not_verified(self):
        import os
        a,c=self.pair('minipc-state-20261101-030000.zip')
        before=a.stat().st_mtime_ns
        a.write_bytes(b'changed')
        os.utime(a,ns=(before,before+1000000000))
        self.assertIsNone(b.read_verified_pair(a,self.mirror))
    def test_bad_dual_receipt_does_not_prune(self):
        a,c = self.pair('minipc-state-20261101-030000.zip')
        c.write_bytes(b'')
        self.pair('minipc-state-20261218-030000.zip');self.pair('minipc-state-20261219-030000.zip')
        b.prune_verified_pairs(self.local,self.mirror,14,dt.datetime(2026,12,20).astimezone())
        self.assertTrue(a.exists())
    def test_prune_only_old_verified_pairs_keep_two_and_unverified_legacy(self):
        old = self.pair('minipc-state-20261101-030000.zip')
        middle = self.pair('minipc-state-20261102-030000.zip')
        newest = self.pair('minipc-state-20261103-030000.zip')
        legacy = self.local / 'minipc-state-20261001-030000.zip';legacy.write_bytes(b'legacy')
        b.prune_verified_pairs(self.local,self.mirror,14,dt.datetime(2026,12,20).astimezone())
        for p in old: self.assertFalse(p.exists())
        for p in (*middle,*newest,legacy): self.assertTrue(p.exists())
    def test_archive_verify_fault_never_publishes(self):
        (self.state / 'state.json').write_bytes(b'{}')
        with patch.object(b,'verify',side_effect=RuntimeError('test verify fault')):
            with self.assertRaisesRegex(RuntimeError,'test verify fault'):
                b.create(self.state,self.local,self.mirror,0,fixture_same_volume=True)
        self.assertFalse(list(self.local.iterdir()));self.assertFalse(list(self.mirror.iterdir()))

if __name__ == '__main__': unittest.main()
