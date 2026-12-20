"""Existing Mini-PC daily backup: verified State ZIP, local + Mistral.
No database, Writer, network share, or scheduled-task changes.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import socket
import stat
import sys
import tempfile
import time
import zipfile

CHUNK = 1024 * 1024
RESERVE_DEFAULT = 25_000_000_000
REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


def say(*args):
    print(*args, flush=True)


def sha_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def free_guard(folder, reserve, required=0):
    if shutil.disk_usage(folder).free < reserve + required:
        raise RuntimeError('BACKUP_DISK_RESERVE_HOLD')


def regular(path, directory=False):
    s = path.lstat()
    if (getattr(s, 'st_file_attributes', 0) & REPARSE or
            (not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)))):
        raise RuntimeError('BACKUP_SOURCE_REPARSE_OR_NONREGULAR_HOLD: ' + str(path))
    return s


def signature(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


def walk(root, excluded_runtime_locks):
    # No whole-tree inventory or stage directory, no following junctions.
    todo = [root]
    while todo:
        folder = todo.pop()
        regular(folder, directory=True)
        with os.scandir(folder) as entries:
            for e in entries:
                p = pathlib.Path(e.path)
                s = e.stat(follow_symlinks=False)
                if getattr(s, 'st_file_attributes', 0) & REPARSE or stat.S_ISLNK(s.st_mode):
                    raise RuntimeError('BACKUP_SOURCE_REPARSE_HOLD: ' + str(p))
                if stat.S_ISDIR(s.st_mode):
                    todo.append(p)
                elif stat.S_ISREG(s.st_mode):
                    # Confirmed in v3_paper_minipc_selective_tick_v1._one_canary_owner:
                    # this exact name is a one-byte, OS-native mutex, never recovery state.
                    if e.name.casefold() == ".v3-existing-owner-cycle.lock":
                        if s.st_size not in (0, 1):
                            raise RuntimeError("BACKUP_RUNTIME_LOCK_UNEXPECTED_SIZE_HOLD: " + str(p))
                        rel = p.relative_to(root).as_posix()
                        excluded_runtime_locks.append(rel)
                        say("BACKUP_RUNTIME_LOCK_EXCLUDED", rel)
                        continue
                    yield p
                else:
                    raise RuntimeError('BACKUP_SOURCE_NONREGULAR_HOLD: ' + str(p))


def stable_snapshot(path, temp_dir, reserve):
    # A single file at a time; retries never write a duplicate ZIP entry.
    last = None
    for attempt in range(3):
        spool = tempfile.SpooledTemporaryFile(max_size=8 * CHUNK, mode='w+b', dir=temp_dir)
        try:
            before = regular(path)
            if before.st_size > 8 * CHUNK:
                free_guard(temp_dir, reserve, before.st_size)
            h = hashlib.sha256()
            copied = 0
            last_report = time.monotonic()
            with path.open('rb') as source:
                if signature(os.fstat(source.fileno())) != signature(before):
                    raise OSError('SOURCE_CHANGED_BEFORE_READ')
                while True:
                    block = source.read(CHUNK)
                    if not block:
                        break
                    copied += len(block)
                    if copied > before.st_size:
                        raise OSError('SOURCE_GREW_DURING_READ')
                    h.update(block)
                    spool.write(block)
                    if time.monotonic() - last_report >= 10:
                        say('BACKUP_FILE_PROGRESS', copied, 'of', before.st_size)
                        last_report = time.monotonic()
                after_fd = os.fstat(source.fileno())
            after_path = regular(path)
            if (copied != before.st_size or signature(after_fd) != signature(before)
                    or signature(after_path) != signature(before)):
                raise OSError('SOURCE_CHANGED_DURING_READ')
            spool.seek(0)
            return spool, copied, h.hexdigest(), before.st_mtime
        except OSError as exc:
            spool.close()
            last = exc
            if attempt < 2:
                time.sleep(0.10 * (attempt + 1))
        except BaseException:
            spool.close()
            raise
    raise RuntimeError('BACKUP_SOURCE_NOT_STABLE: ' + str(path) + ' (' + type(last).__name__ + ')')


def verify(path):
    # Reading each ZIP entry to EOF validates its CRC via zipfile and SHA256 here.
    with zipfile.ZipFile(path, 'r') as z:
        names = {}
        for entry in z.infolist():
            key = entry.filename.casefold()
            if entry.is_dir() or key in names or '\\' in entry.filename or entry.filename.startswith('/') or '..' in entry.filename.split('/'):
                raise RuntimeError('BACKUP_INVALID_OR_DUPLICATE_ENTRY')
            names[key] = entry
        manifest_entry = names.pop('manifest.json', None)
        if manifest_entry is None:
            raise RuntimeError('BACKUP_MANIFEST_MISSING')
        with z.open(manifest_entry) as f:
            manifest = json.load(f)
        if manifest.get('kind') != 'MINIPC_STATE_BACKUP_V1' or not manifest['files'] or len(manifest['files']) != manifest['file_count']:
            raise RuntimeError('BACKUP_MANIFEST_INVALID')
        if len(names) != manifest['file_count']:
            raise RuntimeError('BACKUP_MANIFEST_COUNT_MISMATCH')
        last_report = time.monotonic()
        for i, row in enumerate(manifest['files'], 1):
            key = ('state/' + row['relative_path'].replace('\\', '/')).casefold()
            entry = names.pop(key, None)
            if entry is None or entry.file_size != row['length']:
                raise RuntimeError('BACKUP_MANIFEST_ENTRY_MISMATCH')
            h = hashlib.sha256()
            with z.open(entry) as src:
                for block in iter(lambda: src.read(CHUNK), b''):
                    h.update(block)
            if h.hexdigest() != row['sha256']:
                raise RuntimeError('BACKUP_CONTENT_HASH_MISMATCH')
            if time.monotonic() - last_report >= 10:
                say('BACKUP_VERIFY_PROGRESS', i, 'of', manifest['file_count'])
                last_report = time.monotonic()
        if names:
            raise RuntimeError('BACKUP_UNEXPECTED_ENTRIES')
        return manifest['file_count']


def verified_receipt_path(archive):
    return archive.with_name(archive.name + '.verified.json')


def publish_receipt(archive, data):
    path = verified_receipt_path(archive)
    if path.exists():
        raise RuntimeError('BACKUP_RECEIPT_ALREADY_EXISTS_HOLD')
    fd, tmp_name = tempfile.mkstemp(prefix='backup-receipt-', suffix='.partial', dir=path.parent)
    tmp = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if tmp.read_bytes() != data:
            raise RuntimeError('BACKUP_RECEIPT_VERIFY_HOLD')
        tmp.rename(path)
    finally:
        tmp.unlink(missing_ok=True)


def read_verified_pair(archive, mirror):
    # Only the operator's own exact dated names and both original verification receipts.
    if not re.fullmatch(r'minipc-state-\d{8}-\d{6}\.zip', archive.name):
        return None
    other = mirror / archive.name
    a, b = verified_receipt_path(archive), verified_receipt_path(other)
    try:
        regular(archive); regular(other); regular(a); regular(b)
        if a.stat().st_size > 8192 or b.stat().st_size > 8192:
            return None
        data = a.read_bytes()
        if b.read_bytes() != data:
            return None
        receipt = json.loads(data)
        if (receipt.get('kind') != 'MINIPC_STATE_BACKUP_VERIFIED_V1'
                or receipt.get('archive') != archive.name
                or receipt.get('dual_verified') is not True
                or not re.fullmatch('[0-9a-f]{64}', receipt.get('sha256',''))
                or type(receipt.get('file_count')) is not int or receipt['file_count'] <= 0
                or type(receipt.get('archive_bytes')) is not int or receipt['archive_bytes'] <= 0
                or archive.stat().st_size != receipt['archive_bytes']
                or other.stat().st_size != receipt['archive_bytes']
                or str(archive.stat().st_mtime_ns) != receipt.get('local_mtime_ns')
                or str(other.stat().st_mtime_ns) != receipt.get('mirror_mtime_ns')):
            return None
        stamp = dt.datetime.strptime(archive.name[13:-4], '%Y%m%d-%H%M%S').astimezone()
        return stamp, archive, other, a, b
    except (OSError, ValueError, RuntimeError, TypeError):
        return None


def prune_verified_pairs(backup, mirror, retention_days, now):
    if retention_days < 2:
        raise RuntimeError('BACKUP_RETENTION_MINIMUM_HOLD')
    pairs = [p for a in backup.glob('minipc-state-*.zip') if (p := read_verified_pair(a, mirror)) is not None]
    pairs.sort(key=lambda p: p[0], reverse=True)
    # Always preserve two newer verified dual copies, independent of age. Older
    # unverified legacy artifacts and single-copy recovery files never get removed.
    cutoff = now - dt.timedelta(days=retention_days)
    for stamp, archive, other, a, b in pairs[2:]:
        if stamp >= cutoff or read_verified_pair(archive, mirror) is None:
            continue
        # First remove the Mistral copy; if deletion errors, preserve the local copy.
        other.unlink()
        archive.unlink()
        b.unlink(); a.unlink()
        say('BACKUP_VERIFIED_RETENTION_REMOVED', archive.name)


def create(state, backup, mirror, reserve, retention_days=None, *, fixture_same_volume=False):
    state, backup, mirror = (p.resolve(strict=True) for p in (state, backup, mirror))
    if backup == mirror or state in backup.parents or state in mirror.parents or state == backup or state == mirror:
        raise RuntimeError('BACKUP_TARGET_SCOPE_HOLD')
    if os.name == 'nt' and not fixture_same_volume and backup.drive.casefold() == mirror.drive.casefold():
        raise RuntimeError('BACKUP_TARGET_SAME_DRIVE_HOLD')
    free_guard(backup, reserve)
    free_guard(mirror, reserve)
    say('BACKUP_START', state, 'free_bytes', shutil.disk_usage(backup).free, shutil.disk_usage(mirror).free)
    now = dt.datetime.now().astimezone()
    name = 'minipc-state-' + now.strftime('%Y%m%d-%H%M%S') + '.zip'
    local_final, mirror_final = backup / name, mirror / name
    if local_final.exists() or mirror_final.exists():
        raise RuntimeError('BACKUP_TARGET_EXISTS_HOLD')
    # Unique partial files; never publish an unverified ZIP under freshness name.
    fd, part_name = tempfile.mkstemp(prefix='backup-', suffix='.partial', dir=backup)
    os.close(fd)
    partial = pathlib.Path(part_name)
    manifest_path = None
    mirror_partial = None
    local_verified = False
    try:
        fd, manifest_name = tempfile.mkstemp(prefix='backup-manifest-', suffix='.partial', dir=backup)
        os.close(fd)
        manifest_path = pathlib.Path(manifest_name)
        count, total = 0, 0
        excluded_runtime_locks = []
        seen = set()
        last_report = time.monotonic()
        header = {'kind': 'MINIPC_STATE_BACKUP_V1', 'created_at_local': now.isoformat(),
                  'computer_name': socket.gethostname(), 'source': str(state),
                  'snapshot_scope': 'stable individual files; Writer not stopped; not a point-in-time volume snapshot'}
        with manifest_path.open('w', encoding='utf-8', newline='\n') as mf, zipfile.ZipFile(partial, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
            mf.write(json.dumps(header, ensure_ascii=False)[:-1] + ',"files":[')
            for path in walk(state, excluded_runtime_locks):
                rel = path.relative_to(state).as_posix()
                member = 'State/' + rel
                if '\\' in rel or member.casefold() in seen:
                    raise RuntimeError('BACKUP_DUPLICATE_OR_INVALID_PATH')
                seen.add(member.casefold())
                spool, size, digest, mtime = stable_snapshot(path, backup, reserve)
                try:
                    if size > 8 * CHUNK or count % 256 == 0:
                        free_guard(backup, reserve, size + 65536)
                    with z.open(member, 'w', force_zip64=True) as dest:
                        shutil.copyfileobj(spool, dest, CHUNK)
                finally:
                    spool.close()
                row = {'relative_path': rel.replace('/', '\\'), 'length': size,
                       'last_write_time': dt.datetime.fromtimestamp(mtime).astimezone().isoformat(), 'sha256': digest}
                if count:
                    mf.write(',')
                mf.write(json.dumps(row, ensure_ascii=False))
                count += 1
                total += size
                if count == 1 or time.monotonic() - last_report >= 10:
                    say('BACKUP_COPY_PROGRESS', count, 'files', total, 'original_bytes')
                    last_report = time.monotonic()
            if not count:
                raise RuntimeError('BACKUP_EMPTY_SOURCE_HOLD')
            mf.write('],"file_count":' + str(count) + ',"excluded_runtime_locks":' + json.dumps(excluded_runtime_locks, ensure_ascii=False) + '}')
            mf.flush()
            os.fsync(mf.fileno())
            z.write(manifest_path, 'manifest.json')
        with partial.open('r+b') as f:
            os.fsync(f.fileno())
        say('BACKUP_COPY_COMPLETE', count, 'files', total, 'original_bytes', partial.stat().st_size, 'archive_bytes')
        say('BACKUP_VERIFY_START')
        if verify(partial) != count:
            raise RuntimeError('BACKUP_VERIFY_COUNT_MISMATCH')
        digest = sha_file(partial)
        local_verified = True
        say('BACKUP_CRC_MANIFEST_SHA256_PASS', count, digest)
        free_guard(mirror, reserve, partial.stat().st_size)
        say('BACKUP_MISTRAL_COPY_START')
        fd, mirror_part_name = tempfile.mkstemp(prefix='backup-', suffix='.partial', dir=mirror)
        mirror_partial = pathlib.Path(mirror_part_name)
        with os.fdopen(fd, 'wb') as dest, partial.open('rb') as source:
            shutil.copyfileobj(source, dest, CHUNK)
            dest.flush()
            os.fsync(dest.fileno())
        if sha_file(mirror_partial) != digest or mirror_partial.stat().st_size != partial.stat().st_size:
            raise RuntimeError('BACKUP_MISTRAL_HASH_MISMATCH')
        if local_final.exists() or mirror_final.exists():
            raise RuntimeError('BACKUP_TARGET_RACE_HOLD')
        # On Windows rename fails rather than overwriting an existing final name.
        mirror_partial.rename(mirror_final)
        mirror_partial = None
        partial.rename(local_final)
        local_verified = False
        receipt = json.dumps({'kind':'MINIPC_STATE_BACKUP_VERIFIED_V1', 'archive':name,
                              'file_count':count, 'archive_bytes':local_final.stat().st_size,
                              'sha256':digest, 'dual_verified':True, 'verified_at':dt.datetime.now().astimezone().isoformat(),
                              'local_mtime_ns':str(local_final.stat().st_mtime_ns),
                              'mirror_mtime_ns':str(mirror_final.stat().st_mtime_ns)},
                             sort_keys=True).encode('utf-8')
        # Publish local freshness evidence last, after both physical ZIPs and Mistral receipt.
        publish_receipt(mirror_final, receipt)
        publish_receipt(local_final, receipt)
        say('BACKUP_MISTRAL_COPY_PASS', mirror_final, digest)
        say('BACKUP_VERIFIED_DUAL_PASS', local_final, 'files', count, 'bytes', local_final.stat().st_size, 'sha256', digest)
        if retention_days is not None:
            try:
                prune_verified_pairs(backup, mirror, retention_days, now)
            except OSError as exc:
                # A deferred retention cleanup cannot invalidate the proven new backup.
                say('BACKUP_RETENTION_DEFERRED', type(exc).__name__)
        return local_final, mirror_final
    finally:
        if manifest_path is not None:
            manifest_path.unlink(missing_ok=True)
        if mirror_partial is not None:
            mirror_partial.unlink(missing_ok=True)
        if partial.exists():
            if local_verified:
                # Preserve a good single copy under a name not counted as a normal daily backup.
                hold = backup / ('verified-local-hold-' + name)
                if not hold.exists():
                    partial.rename(hold)
                    say('BACKUP_LOCAL_VERIFIED_HOLD', hold)
                else:
                    say('BACKUP_LOCAL_VERIFIED_HOLD', partial)
            else:
                partial.unlink()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', required=True, type=pathlib.Path)
    p.add_argument('--backup', required=True, type=pathlib.Path)
    p.add_argument('--mirror', required=True, type=pathlib.Path)
    p.add_argument('--reserve-bytes', type=int, default=RESERVE_DEFAULT)
    p.add_argument('--retention-days', type=int, default=14)
    args = p.parse_args()
    if args.reserve_bytes < 0 or args.retention_days < 2:
        raise SystemExit('BACKUP_RESERVE_OR_RETENTION_INVALID')
    # Lower only this running process; no modifications to Writer/scheduled tasks.
    if os.name == 'nt':
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            if not k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000):
                say('BACKUP_PRIORITY_UNCHANGED')
        except Exception:
            say('BACKUP_PRIORITY_UNCHANGED')
    try:
        create(args.state, args.backup, args.mirror, args.reserve_bytes, args.retention_days)
    except (Exception, KeyboardInterrupt) as exc:
        say('BACKUP_HOLD', type(exc).__name__, str(exc))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
