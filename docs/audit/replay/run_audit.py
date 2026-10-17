"""从仓库自带固定ZIP复现审计；所有输出留在当前工作副本validation_runs。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile
import threading
import queue
import stat

ROOT = Path(__file__).parents[3]
AUDIT = ROOT / 'docs/audit'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unpack(date, target):
    public = AUDIT / date
    meta = json.loads((public / 'SNAPSHOT.json').read_text('utf8'))
    manifest = json.loads((public / meta['manifest']).read_text('utf8'))
    archive = public / meta['archive']
    if sha(archive.read_bytes()) != meta['sha256']:
        raise ValueError('snapshot archive SHA256 mismatch')
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        if len(names) != len(set(names)) or set(names) != set(manifest):
            raise ValueError('snapshot entries mismatch')
        for name in names:
            dst = (target / name).resolve()
            if not dst.is_relative_to(target.resolve()):
                raise ValueError('snapshot path escapes fixture')
            data = z.read(name)
            if sha(data) != manifest[name]['sha256'] or len(data) != manifest[name]['bytes']:
                raise ValueError('snapshot file hash mismatch: ' + name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
    return target


def persist(out, logs):
    (out / 'RESULTS.json').write_text(json.dumps(logs, ensure_ascii=False, indent=2), 'utf8')


def run_command(label, argv, out, env, logs, timeout=180):
    # 超时也先落盘命令、部分输出及退出约定，不能让失败证据随异常丢失。
    row = dict(label=label, argv=list(argv), cwd=str(ROOT),
               input='pinned snapshot; fake serial; no device I/O', timeout_seconds=timeout)
    try:
        result = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True,
                                encoding='utf8', errors='replace', timeout=timeout)
        row.update(stdout=result.stdout, stderr=result.stderr, exit_status=result.returncode,
                   timed_out=False, status='PASS' if result.returncode == 0 else 'FAIL')
    except subprocess.TimeoutExpired as exc:
        def decoded(value):
            return value.decode('utf8', errors='replace') if isinstance(value, bytes) else (value or '')
        row.update(stdout=decoded(exc.stdout), stderr=decoded(exc.stderr), exit_status=124,
                   timed_out=True, status='TIMEOUT')
    except OSError as exc:
        row.update(stdout='', stderr=str(exc), exit_status=127, timed_out=False, status='ERROR')
    logs.append(row)
    persist(out, logs)
    print(label, 'exit', row['exit_status'], flush=True)
    return row


def unresolved_absolute(path):
    path = Path(path)
    return path if path.is_absolute() else Path.cwd() / path


def reject_reparse_chain(path):
    # 不先resolve/abspath：保留原路径、父级和“..”，在创建任何目录前检查。
    for entry in reversed((path, *path.parents)):
        try: attrs = entry.lstat()
        except FileNotFoundError: continue
        if stat.S_ISLNK(attrs.st_mode) or getattr(attrs, 'st_file_attributes', 0) & 0x400:
            raise ValueError('reparse point in replay path: ' + str(entry))


def prepare_output(raw):
    root_path = unresolved_absolute(ROOT)
    reject_reparse_chain(root_path)
    if not root_path.is_dir(): raise ValueError('replay root is not a directory')
    path = unresolved_absolute(raw)
    reject_reparse_chain(path)
    root, out = root_path.resolve(), path.resolve()
    if not out.is_relative_to(root / 'validation_runs') or out == root / 'validation_runs' or out.exists():
        raise ValueError('out must be a fresh path under this checkout validation_runs')
    out.mkdir(parents=True)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--round', choices=['20261011', '20261013'], required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--node')
    p.add_argument('--playwright')
    p.add_argument('--browser')
    p.add_argument('--skip-browser', action='store_true')
    a = p.parse_args()
    out = prepare_output(a.out)
    date = '20261011-web-full' if a.round == '20261011' else '20261013-web-recheck'
    public = AUDIT / date
    source = unpack(date, out / 'sample')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMP=str(out / 'temp'), TEMP=str(out / 'temp'))
    Path(env['TEMP']).mkdir()
    logs, failed = [], False
    def command(label, argv):
        nonlocal failed
        row = run_command(label, argv, out, env, logs)
        failed |= row['exit_status'] != 0
    command('supplied', [sys.executable, '-B', '-X', 'utf8', '-m', 'unittest', 'discover', '-s', str(source / 'tests'), '-p', 'test_*.py', '-v'])
    for flags, label in [([], 'backend'), (['-OO'], 'backend_optimized')]:
        argv = [sys.executable, '-B', *flags, '-X', 'utf8', str(public / 'check_backend.py'), '--source', str(source), '--out', str(out / (label + '.json'))]
        if a.round == '20261011':
            argv += ['--pc', str(ROOT / 'PC')]
        command(label, argv)
    if a.skip_browser:
        logs.append(dict(label='browser', status='SKIPPED', argv=None, exit_status=None,
                         reason='explicit --skip-browser; no browser assertions executed'))
        persist(out, logs)
    service = None
    service_log = None
    try:
        if not a.skip_browser:
            if not a.node or not a.playwright:
                raise ValueError('browser audit requires --node and --playwright')
            service_log = (out / 'SERVER_ERROR.txt').open('w', encoding='utf8')
            service = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', str(AUDIT / 'replay/serve_audit.py'), '--source', str(source), '--out', str(out)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=service_log, text=True, encoding='utf8')
            ready = queue.Queue()
            threading.Thread(target=lambda: ready.put(service.stdout.readline()), daemon=True).start()
            info = json.loads(ready.get(timeout=15))
            env['AUDIT_URL'] = info['url']
            env['AUDIT_PLAYWRIGHT'] = str(Path(a.playwright).resolve())
            if a.browser:
                env['AUDIT_BROWSER'] = str(Path(a.browser).resolve())
            (out / 'SERVER.json').write_text(json.dumps(info), 'utf8')
            command('browser', [a.node, str(public / 'check_browser.cjs'), str(out / 'browser')])
    except (ValueError, OSError, queue.Empty, KeyError) as exc:
        failed = True
        logs.append(dict(label='browser_startup', status='ERROR', exit_status=1, error=repr(exc)))
        persist(out, logs)
    finally:
        if service is not None:
            service.terminate()
            try: service.wait(timeout=10)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()
            service.stdout.close()
        if service_log is not None:
            service_log.close()
    print('REPLAY', a.round, 'FAIL' if failed else 'PASS', 'PYTHON_ONLY_BROWSER_SKIPPED' if a.skip_browser else 'FULL_BROWSER', 'PINNED_SOURCE NO_DEVICE_IO')
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
