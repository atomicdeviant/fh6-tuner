"""APEX painter process: read-only discovery, backed-up import, guarded recovery."""
import json
import os
from pathlib import Path
import site
import sys
import time
import re

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Reuse this workspace's isolated painter dependencies when present.
if not getattr(sys, 'frozen', False):
    site.addsitedir(str(ROOT / 'runtime/studio-test-deps'))


def atomic_status(job, phase, message, **extra):
    path = job / 'status.tmp'
    path.write_text(json.dumps({'phase':phase,'message':message,**extra}), encoding='utf-8')
    # Windows readers/virus scanners can briefly deny replacement of an open file.
    for attempt in range(20):
        try:
            os.replace(path, job / 'status.json')
            break
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(.05)


def run(job):
    import psutil
    import fh6_typecode_probe as probe
    import fh6_typecode_export as exporter
    import fh6_typecode_import as importer
    count = json.loads((job / 'request.json').read_text())['template_count']
    def cancelled():
        if (job / 'cancel.request').exists():
            raise InterruptedError('Launch cancelled before memory writes.')
    cancelled()
    games = [p for p in psutil.process_iter(['name']) if (p.info['name'] or '').lower() in ('forzahorizon6.exe','forzahorizon6-win64-shipping.exe')]
    if len(games) != 1:
        raise ValueError('Open one FH6 instance and load your template in Vinyl Group Editor.')
    process = games[0]; pid = process.pid; started = process.create_time()
    atomic_status(job,'scanning',f'Finding the {count}-layer template. Keep Vinyl Group Editor open; this can take a few minutes.')
    original_log = probe.log
    scan_started = time.time()
    def progress(message):
        cancelled(); original_log(message)
        match = re.search(r'Scanned (\d+)/(\d+) regions', message)
        extra = {'scan_started':scan_started}
        if match:
            extra.update(scan_completed=int(match[1]),scan_total=int(match[2]))
        atomic_status(job,'scanning',message,**extra)
    probe.log = progress
    original_read = probe.read_memory
    reads = 0
    def cancellable_read(*args):
        nonlocal reads
        reads += 1
        if reads % 1024 == 0: cancelled()
        return original_read(*args)
    probe.read_memory = cancellable_read
    handle = probe.open_process(pid)
    try:
        candidates = probe.scan_count_groups(handle,count,180,count)
    finally:
        probe.k32.CloseHandle(handle)
    cancelled()
    strong = [c for c in candidates if c.get('valid_ptrs') == count and c.get('sample_ok_count') == count]
    if len(strong) != 1:
        raise ValueError(f'Found {len(strong)} valid template candidates. Save/reopen only your plain-circle template, ungroup it, and check the exact layer count.')
    candidate=strong[0];group=int(candidate['group'],16);table=int(candidate['table'],16)
    report=job/'probe.json';report.write_text(json.dumps({'count':count,'candidates':candidates}),encoding='utf-8')
    atomic_status(job,'validating','Validating every layer and saving the original template.')
    sys.argv=['export','--pid',str(pid),'--group',hex(group),'--table',hex(table),'--count',str(count),
              '--probe-report',str(report),'--out',str(job/'original.json'),'--report',str(job/'original-report.json'),'--include-raw']
    try:
        exporter.main()
    except SystemExit as exc:
        refusal_path=job/'original-report.json'
        refusal=json.loads(refusal_path.read_text()) if refusal_path.exists() else {}
        reasons='; '.join(refusal.get('validation_reasons',[]))
        raise ValueError('Template validation stopped before any writes. Open the saved circle template, '
                         'ungroup it into individual layers, and use Prepared circles with its exact count. '
                         +(reasons or f'Exporter exited with code {exc.code}.')) from exc
    original=json.loads((job/'original-report.json').read_text())
    if original['failure_count'] or len(original['layers'])!=count:
        raise ValueError('Some template layers could not be read. No writes started.')
    def check_identity(h):
        if psutil.Process(pid).create_time()!=started:
            raise RuntimeError('The FH6 process changed. Stop and reopen the template.')
        valid,reasons=exporter.validate_editable_group(exporter.read_group_metadata(h,group),count,table)
        if not valid: raise RuntimeError('Destination group changed: '+str(reasons))
        for row in original['layers']:
            if exporter.ptr_at(h,table,row['index'])!=int(row['ptr'],16):
                raise RuntimeError('Destination layer pointers changed.')
    h=exporter.open_process(pid)
    try:
        check_identity(h)
        for row in original['layers']:
            ptr=int(row['ptr'],16);raw=exporter.read_memory(h,ptr,row['read_size'])
            if raw.hex()!=row['raw_hex'] or raw[0x7A:0x7C]!=b'\x66\x00' or raw[0x74:0x78]!=b'\xff'*4 or raw[0x78]!=0:
                raise ValueError('Template must contain unchanged, ungrouped plain white circles. No writes started.')
    finally:
        exporter.close_handle(h)
    cancelled()
    # The importer persists and fsyncs the complete backup before this callback runs.
    real_write=importer.write_memory
    attempted=[]
    writing=False
    def tracked_write(h,address,raw,write):
        nonlocal writing
        if not writing:
            cancelled(); check_identity(h)
            for row in original['layers']:
                if importer.read_memory(h,int(row['ptr'],16),row['read_size']).hex()!=row['raw_hex']:
                    raise RuntimeError('Template contents changed before writing. No writes started.')
            atomic_status(job,'writing','Importing and verifying shapes. Keep FH6 on this screen; cancellation is deferred during writes.')
            writing=True
        before=importer.read_memory(h,address,len(raw))
        attempted.append((address,before,raw))
        real_write(h,address,raw,write)
    importer.write_memory=tracked_write
    sys.argv=['import','--pid',str(pid),'--table',hex(table),'--json',str(job/'geometry.json'),'--template-count',str(count),
              '--clear-unused','--backup',str(job/'backup.json'),'--report',str(job/'import-report.json'),'--write']
    try:
        importer.main()
    except BaseException as exc:
        if not attempted: raise
        atomic_status(job,'recovering','Import failed. Checking whether the original fields can be safely restored.')
        recovery='not attempted'
        h=None
        try:
            h=importer.open_process(pid,True);check_identity(h)
            for address,before,after in attempted:
                actual=importer.read_memory(h,address,len(before))
                if any(v not in (a,b) for v,a,b in zip(actual,before,after)):
                    raise RuntimeError('A written field changed unexpectedly; automatic recovery refused.')
            for address,before,_ in reversed(attempted):
                real_write(h,address,before,True)
                if importer.read_memory(h,address,len(before))!=before:
                    raise RuntimeError('Recovery readback failed.')
            recovery='Original written fields restored and verified.'
        except Exception as recovery_error:
            recovery=f'Incomplete recovery: {recovery_error}. Keep the editor unchanged and retain backup.json.'
        finally:
            if h is not None:importer.close_handle(h)
        atomic_status(job,'failed',f'{exc} {recovery}',recovery=recovery)
        return
    atomic_status(job,'done','Import verified. Save this vinyl group under a new name, exit and reopen it, then apply it to your car.')


def main(argv=None):
    job=Path((sys.argv[1:] if argv is None else argv)[0])
    mutex=None
    try:
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.argtypes=(wintypes.LPVOID,wintypes.BOOL,wintypes.LPCWSTR)
        kernel.CreateMutexW.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=(wintypes.HANDLE,)
        mutex=kernel.CreateMutexW(None,False,'Local\\APEXStudioPainter')
        if not mutex or ctypes.get_last_error()==183:
            raise RuntimeError('Another Studio painter worker is already running. Wait for it to finish.')
        atomic_status(job,'starting','Starting isolated painter worker…')
        request = json.loads((job / 'request.json').read_text())
        if request.get('prepare_template'):
            from tuning_companion.studio_prepare import prepare
            prepare(job, lambda phase,message,**extra: atomic_status(job,phase,message,**extra), request['template_count'])
        if request.get('prepare_only'):
            atomic_status(job,'done',f"Prepared, saved and reopened {request['template_count']} white circles. The template is ready for Launch into FH6.", template_count=request['template_count'])
        else:
            run(job)
    except InterruptedError as exc:
        atomic_status(job,'cancelled',str(exc))
    except BaseException as exc:
        atomic_status(job,'failed',f'{type(exc).__name__}: {exc}. See worker.log for diagnostics.')
        raise
    finally:
        if mutex:kernel.CloseHandle(mutex)


if __name__=='__main__':
    main()
