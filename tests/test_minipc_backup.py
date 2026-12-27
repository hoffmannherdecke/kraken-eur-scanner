import datetime as dt
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
import time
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

    def test_retention_before_new_backup_keeps_two_and_unknowns(self):
        pairs = [self.pair(f'minipc-state-2026110{i}-030000.zip') for i in range(1,4)]
        unknown = self.local / 'backup-unknown.partial'; unknown.write_bytes(b'unknown')
        (self.state / 'state.json').write_bytes(b'{}')
        with patch.object(b,'free_guard',side_effect=RuntimeError('test reserve')):
            with self.assertRaisesRegex(RuntimeError,'test reserve'):
                b.create(self.state,self.local,self.mirror,0,7,fixture_same_volume=True)
        self.assertFalse(pairs[0][0].exists())
        self.assertTrue(all(x.exists() for pair in pairs[1:] for x in pair))
        self.assertTrue(unknown.exists())

    def test_only_owned_stale_scratch_cleaned_after_verified_backup(self):
        stale = self.local / 'minipc-backup-v2-zip-abcdefgh.partial'
        fresh = self.mirror / 'minipc-backup-v2-mirror-abcdefgh.partial'
        legacy = self.local / 'backup-oldpartial.partial'
        receipt = self.local / 'minipc-backup-v2-receipt-abcdefgh.partial'
        hold = self.local / 'verified-local-hold-minipc-state-20261101-030000.zip'
        for path in (stale,fresh,legacy,hold,receipt): path.write_bytes(b'test')
        for path in (stale,legacy,hold,receipt): os.utime(path, (time.time()-200000,)*2)
        (self.state / 'state.json').write_bytes(b'{}')
        b.create(self.state,self.local,self.mirror,0,7,fixture_same_volume=True)
        self.assertFalse(stale.exists())
        self.assertTrue(all(x.exists() for x in (fresh,legacy,hold,receipt)))

    def test_failed_mirror_preserves_verified_local_and_no_freshness(self):
        (self.state / 'state.json').write_bytes(b'{}')
        with patch.object(b,'copy_and_hash',side_effect=OSError('mirror failed')):
            with self.assertRaisesRegex(OSError,'mirror failed'):
                b.create(self.state,self.local,self.mirror,0,fixture_same_volume=True)
        holds=list(self.local.glob('verified-local-hold-*.zip'))
        self.assertEqual(len(holds),1)
        self.assertEqual(b.verify(holds[0]),1)
        self.assertFalse(b.verified_pairs(self.local,self.mirror))
        self.assertFalse(list(self.mirror.iterdir()))

    def test_mirror_readback_detects_corruption(self):
        (self.state / 'state.json').write_bytes(b'{}')
        with patch.object(b,'sha_file',return_value='0'*64):
            with self.assertRaisesRegex(RuntimeError,'MISTRAL_HASH_MISMATCH'):
                b.create(self.state,self.local,self.mirror,0,fixture_same_volume=True)
        self.assertFalse(b.verified_pairs(self.local,self.mirror))
        self.assertEqual(len(list(self.local.glob('verified-local-hold-*.zip'))),1)

    def test_restore_selector_rejects_unverified_and_corrupt_newer(self):
        (self.state / 'state.json').write_bytes(b'{}')
        good,_ = b.create(self.state,self.local,self.mirror,0,fixture_same_volume=True)
        self.pair('minipc-state-20990101-030000.zip',b'not a zip')
        (self.local/'minipc-state-20990102-030000.zip').write_bytes(b'unknown')
        self.assertEqual(b.verified_restore_source(self.local,self.mirror),good)

    def test_restore_survives_either_copy_loss(self):
        (self.state / 'state.json').write_bytes(b'{}')
        local,mirror = b.create(self.state,self.local,self.mirror,0,fixture_same_volume=True)
        self.assertEqual(b.verified_restore_source(self.local),local)
        local.unlink()
        self.assertFalse(b.verified_pairs(self.local,self.mirror))
        self.assertEqual(b.verified_restore_source(self.local,self.mirror),mirror.resolve())

    def test_invalid_receipt_not_an_archive_proof(self):
        a,c=self.pair('minipc-state-20261101-030000.zip')
        for x in (a,c): b.verified_receipt_path(x).write_bytes(b'[]')
        self.assertIsNone(b.read_verified_pair(a,self.mirror))

    def test_invalid_cli_target_does_not_create_lock_in_state(self):
        import sys
        with patch.object(sys, 'argv', ['backup','--state',str(self.state),
                            '--backup',str(self.state),'--mirror',str(self.mirror), '--reserve-bytes','0']):
            with self.assertRaises(SystemExit): b.main()
        self.assertFalse(list(self.state.iterdir()))

    def test_exclusive_operator_lock(self):
        with b.exclusive_backup(self.local):
            with self.assertRaisesRegex(RuntimeError,'ALREADY_RUNNING'):
                with b.exclusive_backup(self.local): self.fail('second operator admitted')
        with b.exclusive_backup(self.local): pass

    @unittest.skipUnless(os.name == 'nt', 'native Windows share-delete contract')
    def test_native_shared_delete_access(self):
        # Windows MoveFileEx may still refuse replacing an open destination.
        # Prove the actual share contract, not an unsupported rename guarantee.
        path=self.state/'state.json'; path.write_bytes(b'old')
        create_file,close_handle,ctypes=b.windows_source_api()
        with b.open_source(path) as source:
            other=create_file(str(path),0x00010000,7,None,3,0,None)
            self.assertNotEqual(other,ctypes.c_void_p(-1).value)
            close_handle(other)
            self.assertEqual(source.read(),b'old')

    def test_multichunk_snapshot_releases_each_handle_and_verifies_content(self):
        source=self.state/'large.bin'; data=b'a'*(9*b.CHUNK)+b'last'; source.write_bytes(data)
        original=b.open_source; opens=[]; active=[]
        @contextmanager
        def counted(path):
            self.assertFalse(active)
            with original(path) as handle:
                active.append(handle); opens.append(path)
                try: yield handle
                finally: active.pop()
        with patch.object(b,'open_source',side_effect=counted):
            spool,size,digest,_=b.stable_snapshot(source,self.local,0)
        try:
            self.assertEqual(size,len(data)); self.assertEqual(spool.read(),data)
            self.assertEqual(digest,hashlib.sha256(data).hexdigest()); self.assertEqual(len(opens),10)
        finally: spool.close()

    def test_source_change_after_snapshot_is_not_silently_admitted(self):
        source=self.state/'state.json'; source.write_bytes(b'old')
        original=b.open_source
        @contextmanager
        def changed(path):
            with original(path) as handle:
                yield handle
            replacement=self.state/'replacement'; replacement.write_bytes(os.urandom(23))
            os.replace(replacement, source)
        with patch.object(b,'open_source',side_effect=changed):
            with self.assertRaisesRegex(RuntimeError,'SOURCE_NOT_STABLE'):
                b.stable_snapshot(source,self.local,0)

if __name__ == '__main__': unittest.main()
