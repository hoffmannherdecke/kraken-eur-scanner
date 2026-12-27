"""Existing Mini-PC three-day backup: verified State ZIP, local + Mistral.
No database, Writer, network share, or scheduled-task changes.
"""
import argparse
from contextlib import contextmanager
from functools import lru_cache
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
KEEP_VERIFIED_PAIRS = 3
SCRATCH_PREFIX = "minipc-backup-v2-"
SCRATCH_MAX_AGE = 48 * 3600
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


@lru_cache(maxsize=1)
def windows_source_api():
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    create_file = k32.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    return create_file, k32.CloseHandle, ctypes


def open_source(path):
    # Windows permits shared read/write/delete access, but MoveFileEx may
    # still refuse replacing an open destination. Keep the handle short-lived.
    # stable_snapshot requires the exact source identity on each read.
    if os.name != 'nt':
        return path.open('rb')
    import msvcrt
    create_file, close_handle, ctypes = windows_source_api()
    # GENERIC_READ, share READ|WRITE|DELETE, OPEN_EXISTING, OPEN_REPARSE_POINT.
    native_path = str(path)
    if len(native_path) >= 248 and not native_path.startswith('\\\\?\\'):
        if native_path.startswith('\\\\'):
            native_path = '\\\\?\\UNC\\' + native_path[2:]
        else:
            native_path = '\\\\?\\' + native_path
    handle = create_file(native_path, 0x80000000, 7, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        close_handle(handle)
        raise
    try:
        return os.fdopen(fd, 'rb')
    except BaseException:
        os.close(fd)
        raise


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
            # Read at most one MiB per open handle (plus one EOF sentinel
            # byte on the final read). Release BEFORE hashing/spooling, logging
            # and ZIP compression: an active Windows replacement must not wait
            # behind slow backup disk writes or long multi-MiB reads. Every
            # reopen must prove the same exact file/size/mtime and full length.
            while True:
                remaining = before.st_size - copied
                expected = min(CHUNK, remaining)
                requested = remaining + 1 if remaining <= CHUNK else CHUNK
                with open_source(path) as source:
                    opened = os.fstat(source.fileno())
                    if (not stat.S_ISREG(opened.st_mode) or getattr(opened, 'st_file_attributes', 0) & REPARSE
                            or signature(opened) != signature(before)):
                        raise OSError('SOURCE_CHANGED_BEFORE_READ')
                    if copied:
                        source.seek(copied)
                    block = source.read(requested)
                    after_fd = os.fstat(source.fileno())
                if len(block) != expected or signature(after_fd) != signature(before):
                    raise OSError('SOURCE_CHANGED_DURING_READ')
                copied += len(block)
                h.update(block)
                spool.write(block)
                if time.monotonic() - last_report >= 10:
                    say('BACKUP_FILE_PROGRESS', copied, 'of', before.st_size)
                    last_report = time.monotonic()
                if copied == before.st_size:
                    break
            if signature(regular(path)) != signature(before):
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
    fd, tmp_name = tempfile.mkstemp(prefix=SCRATCH_PREFIX + 'receipt-', suffix='.partial', dir=path.parent)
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


def read_verified_copy(archive, role):
    # A proof records that both copies were verified at creation. A later
    # disaster may destroy either drive; the surviving copy remains usable
    # after actual archive hash + per-entry verification on the restore path.
    if role not in ('local', 'mirror') or not re.fullmatch(r'minipc-state-\d{8}-\d{6}\.zip', archive.name):
        return None
    proof = verified_receipt_path(archive)
    try:
        info = regular(archive)
        if regular(proof).st_size > 8192:
            return None
        data = proof.read_bytes()
        receipt = json.loads(data)
        if (not isinstance(receipt, dict) or receipt.get('kind') != 'MINIPC_STATE_BACKUP_VERIFIED_V1'
                or receipt.get('archive') != archive.name
                or receipt.get('dual_verified') is not True
                or not re.fullmatch('[0-9a-f]{64}', receipt.get('sha256',''))
                or type(receipt.get('file_count')) is not int or receipt['file_count'] <= 0
                or type(receipt.get('archive_bytes')) is not int or receipt['archive_bytes'] <= 0
                or info.st_size != receipt['archive_bytes']
                or str(info.st_mtime_ns) != receipt.get(role + '_mtime_ns')):
            return None
        stamp = dt.datetime.strptime(archive.name[13:-4], '%Y%m%d-%H%M%S').astimezone()
        return stamp, data, receipt
    except (OSError, ValueError, RuntimeError, TypeError):
        return None


def read_verified_pair(archive, mirror):
    # Retention requires BOTH exact, unchanged archives and matching receipts.
    other = mirror / archive.name
    left, right = read_verified_copy(archive, 'local'), read_verified_copy(other, 'mirror')
    if left is None or right is None or left[1] != right[1]:
        return None
    return left[0], archive, other, verified_receipt_path(archive), verified_receipt_path(other)


def verified_pairs(backup, mirror):
    pairs = [p for a in backup.glob('minipc-state-*.zip') if (p := read_verified_pair(a, mirror)) is not None]
    return sorted(pairs, key=lambda p: p[0], reverse=True)


def prune_verified_pairs(backup, mirror, newly_verified):
    # Rotation is count-based, NEVER driven by age or a failed attempt. A
    # fourth successful generation replaces the oldest of three verified pairs.
    pairs = verified_pairs(backup, mirror)
    keep = pairs[:KEEP_VERIFIED_PAIRS]
    if not any(item[1] == newly_verified for item in keep):
        raise RuntimeError('BACKUP_NEW_PAIR_NOT_IN_KEEP_SET')
    for _, archive, other, a, b in pairs[KEEP_VERIFIED_PAIRS:]:
        if any(read_verified_pair(item[1], mirror) is None for item in keep):
            raise RuntimeError('BACKUP_RETENTION_KEEP_SET_CHANGED')
        if read_verified_pair(archive, mirror) is None:
            continue
        # First remove Mistral copy; on failure preserve the remaining local copy.
        other.unlink()
        archive.unlink()
        b.unlink(); a.unlink()
        say('BACKUP_VERIFIED_RETENTION_REMOVED', archive.name)


def incomplete_zip_scratch(path, info):
    # Python's own ZIP writer emits an EOCD record in the final <= 65557 bytes.
    # Do NOT discard complete-looking archives, unreadable files or unknown formats.
    limit = min(info.st_size, 65557)
    with path.open('rb') as handle:
        if signature(os.fstat(handle.fileno())) != signature(info):
            return False
        handle.seek(-limit, os.SEEK_END)
        tail = handle.read(limit)
        if len(tail) != limit or signature(os.fstat(handle.fileno())) != signature(info):
            return False
    return b'PK\x05\x06' not in tail


def clean_stale_scratch(backup, mirror, now):
    # Only after a new successful dual backup and under the existing operator lock.
    # Legacy and current exact operator scratch names are recognized; uncertain
    # nonempty ZIPs, receipts, and verified single-copy holds stay untouched.
    for folder in (backup, mirror):
        for path in folder.iterdir():
            name = path.name
            manifest = re.fullmatch(r'(?:backup-manifest-|minipc-backup-v2-manifest-)[a-z0-9_]{8}\.partial', name)
            staged_zip = re.fullmatch(r'(?:backup-|minipc-backup-v2-(?:zip|mirror)-)[a-z0-9_]{8}\.partial', name)
            named_zip = re.fullmatch(r'minipc-state-\d{8}-\d{6}\.zip', name)
            if not (manifest or staged_zip or named_zip):
                continue
            try:
                info = regular(path)
                if now.timestamp() - info.st_mtime < SCRATCH_MAX_AGE:
                    continue
                if named_zip:
                    proof = verified_receipt_path(path)
                    if info.st_size != 0 or proof.exists() or proof.is_symlink():
                        continue
                if staged_zip and not incomplete_zip_scratch(path, info):
                    continue
                if signature(regular(path)) != signature(info):
                    continue
                path.unlink()
                say('BACKUP_STALE_SCRATCH_REMOVED', name, info.st_size)
            except (OSError, RuntimeError) as exc:
                say('BACKUP_STALE_SCRATCH_DEFERRED', type(exc).__name__)


def report_residuals(backup, mirror):
    for folder in (backup, mirror):
        count, total = 0, 0
        for pattern in ('*.partial', 'verified-local-hold-*.zip'):
            for path in folder.glob(pattern):
                try:
                    info = regular(path)
                    count += 1
                    total += info.st_size
                except (OSError, RuntimeError):
                    continue
        if count:
            say('BACKUP_RESIDUAL_REVIEW', folder, count, total)


@contextmanager
def exclusive_backup(backup):
    # Scheduler IgnoreNew is retained. The lock also protects against accidental
    # overlapping manual invocations and stale scratch cleanup. OS releases on kill.
    path = backup / '.minipc-backup.lock'
    if path.exists() or path.is_symlink():
        regular(path)
    with path.open('a+b') as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b'0'); handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('BACKUP_ALREADY_RUNNING_HOLD') from exc
        yield


def copy_and_hash(source, dest):
    h = hashlib.sha256()
    for block in iter(lambda: source.read(CHUNK), b''):
        dest.write(block)
        h.update(block)
    return h.hexdigest()


def validate_targets(state, backup, mirror, *, fixture_same_volume=False):
    state, backup, mirror = (p.resolve(strict=True) for p in (state, backup, mirror))
    if backup == mirror or state in backup.parents or state in mirror.parents or state == backup or state == mirror:
        raise RuntimeError('BACKUP_TARGET_SCOPE_HOLD')
    if os.name == 'nt' and not fixture_same_volume and backup.drive.casefold() == mirror.drive.casefold():
        raise RuntimeError('BACKUP_TARGET_SAME_DRIVE_HOLD')
    return state, backup, mirror


def create(state, backup, mirror, reserve, *, fixture_same_volume=False):
    state, backup, mirror = validate_targets(state, backup, mirror, fixture_same_volume=fixture_same_volume)
    now = dt.datetime.now().astimezone()
    # Never retire an existing recovery point or orphan before a fresh dual
    # copy is published. If capacity is insufficient, fail without deletion.
    free_guard(backup, reserve)
    free_guard(mirror, reserve)
    say('BACKUP_START', state, 'free_bytes', shutil.disk_usage(backup).free, shutil.disk_usage(mirror).free)
    name = 'minipc-state-' + now.strftime('%Y%m%d-%H%M%S') + '.zip'
    local_final, mirror_final = backup / name, mirror / name
    if local_final.exists() or mirror_final.exists():
        raise RuntimeError('BACKUP_TARGET_EXISTS_HOLD')
    # Unique partial files; never publish an unverified ZIP under freshness name.
    fd, part_name = tempfile.mkstemp(prefix=SCRATCH_PREFIX + 'zip-', suffix='.partial', dir=backup)
    os.close(fd)
    partial = pathlib.Path(part_name)
    manifest_path = None
    mirror_partial = None
    local_verified = False
    try:
        fd, manifest_name = tempfile.mkstemp(prefix=SCRATCH_PREFIX + 'manifest-', suffix='.partial', dir=backup)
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
        verified_signature = signature(regular(partial))
        if verify(partial) != count:
            raise RuntimeError('BACKUP_VERIFY_COUNT_MISMATCH')
        if signature(regular(partial)) != verified_signature:
            raise RuntimeError('BACKUP_LOCAL_CHANGED_DURING_VERIFY')
        local_verified = True
        # A hard termination after verification must preserve this local restore
        # candidate; it is no longer an expendable scratch file.
        hold = backup / ('verified-local-hold-' + name)
        if hold.exists():
            raise RuntimeError('BACKUP_LOCAL_HOLD_EXISTS')
        partial.rename(hold)
        partial = hold
        say('BACKUP_LOCAL_CONTENT_VERIFIED', count)
        free_guard(mirror, reserve, partial.stat().st_size)
        say('BACKUP_MISTRAL_COPY_START')
        fd, mirror_part_name = tempfile.mkstemp(prefix=SCRATCH_PREFIX + 'mirror-', suffix='.partial', dir=mirror)
        mirror_partial = pathlib.Path(mirror_part_name)
        with os.fdopen(fd, 'wb') as dest, partial.open('rb') as source:
            if signature(os.fstat(source.fileno())) != verified_signature:
                raise RuntimeError('BACKUP_LOCAL_CHANGED_BEFORE_MIRROR')
            digest = copy_and_hash(source, dest)
            if signature(os.fstat(source.fileno())) != verified_signature:
                raise RuntimeError('BACKUP_LOCAL_CHANGED_DURING_MIRROR')
            dest.flush()
            os.fsync(dest.fileno())
        if signature(regular(partial)) != verified_signature:
            raise RuntimeError('BACKUP_LOCAL_CHANGED_DURING_MIRROR')
        say('BACKUP_CRC_MANIFEST_SHA256_PASS', count, digest)
        mirror_signature = signature(regular(mirror_partial))
        if (sha_file(mirror_partial) != digest or mirror_signature[2] != verified_signature[2]
                or signature(regular(mirror_partial)) != mirror_signature):
            raise RuntimeError('BACKUP_MISTRAL_HASH_MISMATCH')
        if signature(regular(partial)) != verified_signature:
            raise RuntimeError('BACKUP_LOCAL_CHANGED_BEFORE_PROMOTION')
        if local_final.exists() or mirror_final.exists():
            raise RuntimeError('BACKUP_TARGET_RACE_HOLD')
        # On Windows rename fails rather than overwriting an existing final name.
        mirror_partial.rename(mirror_final)
        mirror_partial = None
        partial.rename(local_final)
        local_verified = False
        if (signature(regular(local_final)) != verified_signature or
                signature(regular(mirror_final)) != mirror_signature):
            raise RuntimeError('BACKUP_PROMOTED_ARCHIVE_CHANGED')
        receipt = json.dumps({'kind':'MINIPC_STATE_BACKUP_VERIFIED_V1', 'archive':name,
                              'file_count':count, 'archive_bytes':verified_signature[2],
                              'sha256':digest, 'dual_verified':True, 'verified_at':dt.datetime.now().astimezone().isoformat(),
                              'local_mtime_ns':str(verified_signature[3]),
                              'mirror_mtime_ns':str(mirror_signature[3])},
                             sort_keys=True).encode('utf-8')
        # Publish local freshness evidence last, after both physical ZIPs and Mistral receipt.
        publish_receipt(mirror_final, receipt)
        publish_receipt(local_final, receipt)
        if read_verified_pair(local_final, mirror) is None:
            raise RuntimeError('BACKUP_PUBLISHED_DUAL_PROOF_INVALID')
        say('BACKUP_MISTRAL_COPY_PASS', mirror_final, digest)
        say('BACKUP_VERIFIED_DUAL_PASS', local_final, 'files', count, 'bytes', local_final.stat().st_size, 'sha256', digest)
        try:
            prune_verified_pairs(backup, mirror, local_final)
        except (OSError, RuntimeError) as exc:
            # Cleanup failures must not invalidate a proven new backup.
            say('BACKUP_RETENTION_DEFERRED', type(exc).__name__)
        try:
            clean_stale_scratch(backup, mirror, now)
            manifest_path.unlink(missing_ok=True)
            manifest_path = None
            report_residuals(backup, mirror)
        except OSError as exc:
            say('BACKUP_SCRATCH_CLEANUP_DEFERRED', type(exc).__name__)
        return local_final, mirror_final
    finally:
        for scratch in (manifest_path, mirror_partial):
            if scratch is not None:
                try:
                    scratch.unlink(missing_ok=True)
                except OSError as exc:
                    say('BACKUP_SCRATCH_CLEANUP_DEFERRED', type(exc).__name__)
        if partial.exists():
            if local_verified:
                # Preserve a good single copy under a name not counted as a normal scheduled backup.
                hold = backup / ('verified-local-hold-' + name)
                if partial != hold and not hold.exists():
                    partial.rename(hold)
                    say('BACKUP_LOCAL_VERIFIED_HOLD', hold)
                else:
                    say('BACKUP_LOCAL_VERIFIED_HOLD', partial)
            else:
                partial.unlink()


def verified_restore_source(backup, mirror=None):
    candidates = []
    for folder, role in ((backup, 'local'), (mirror, 'mirror')):
        if folder is not None:
            for path in folder.glob('minipc-state-*.zip'):
                proof = read_verified_copy(path, role)
                if proof is not None:
                    candidates.append((proof[0], path, role, proof))
    candidates.sort(key=lambda x: x[0], reverse=True)
    for _, path, role, proof in candidates:
        try:
            evidence = proof[2]
            if (verify(path) == evidence['file_count'] and
                    sha_file(path) == evidence['sha256'] and
                    read_verified_copy(path, role) == proof):
                return path.resolve(strict=True)
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, zipfile.BadZipFile):
            continue
    raise RuntimeError('BACKUP_NO_VERIFIED_RESTORE_SOURCE')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state', type=pathlib.Path)
    p.add_argument('--verify-latest-for-restore', action='store_true')
    p.add_argument('--backup', required=True, type=pathlib.Path)
    p.add_argument('--mirror', type=pathlib.Path)
    p.add_argument('--reserve-bytes', type=int, default=RESERVE_DEFAULT)
    args = p.parse_args()
    if args.reserve_bytes < 0:
        raise SystemExit('BACKUP_RESERVE_INVALID')
    if args.verify_latest_for_restore:
        if args.state is not None:
            p.error('restore verification cannot be combined with backup creation')
        try:
            print(verified_restore_source(args.backup, args.mirror), flush=True)
        except (OSError, RuntimeError) as exc:
            say('BACKUP_RESTORE_HOLD', type(exc).__name__, str(exc))
            raise SystemExit(1)
        return
    if args.state is None or args.mirror is None:
        p.error('--state and --mirror are required for backup creation')
    # Lower only this running process; no modifications to Writer/scheduled tasks.
    if os.name == 'nt':
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            # True Windows background mode lowers I/O and memory priority too.
            if not k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00100000):
                if not k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000):
                    say('BACKUP_PRIORITY_UNCHANGED')
        except Exception:
            say('BACKUP_PRIORITY_UNCHANGED')
    try:
        # Validate before even creating the operator lock; invalid CLI targets
        # must not leave a file in live State or a non-admitted volume.
        state, backup, mirror = validate_targets(args.state, args.backup, args.mirror)
        with exclusive_backup(backup):
            create(state, backup, mirror, args.reserve_bytes)
    except (Exception, KeyboardInterrupt) as exc:
        say('BACKUP_HOLD', type(exc).__name__, str(exc))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
