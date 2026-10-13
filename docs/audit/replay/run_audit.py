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

ROOT = Path(__file__).resolve().parents[3]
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


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--round', choices=['20261011', '20261013'], required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--node')
    p.add_argument('--playwright')
    p.add_argument('--browser')
    p.add_argument('--skip-browser', action='store_true')
    a = p.parse_args()
    out = Path(a.out).resolve()
    if not out.is_relative_to((ROOT / 'validation_runs').resolve()) or out.exists():
        raise ValueError('out must be a fresh path under this checkout validation_runs')
    out.mkdir(parents=True)
    date = '20261011-web-full' if a.round == '20261011' else '20261013-web-recheck'
    public = AUDIT / date
    source = unpack(date, out / 'sample')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TMP=str(out / 'temp'), TEMP=str(out / 'temp'))
    Path(env['TEMP']).mkdir()
    logs, failed = [], False
    def command(label, argv):
        nonlocal failed
        result = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf8', errors='replace', timeout=180)
        logs.append(dict(label=label, argv=argv, cwd=str(ROOT), input='pinned snapshot; fake serial; no device I/O', stdout=result.stdout, stderr=result.stderr, exit_status=result.returncode))
        print(label, 'exit', result.returncode, flush=True)
        failed |= result.returncode != 0
        (out / 'RESULTS.json').write_text(json.dumps(logs, ensure_ascii=False, indent=2), 'utf8')
    command('supplied', [sys.executable, '-B', '-X', 'utf8', '-m', 'unittest', 'discover', '-s', str(source / 'tests'), '-p', 'test_*.py', '-v'])
    for flags, label in [([], 'backend'), (['-OO'], 'backend_optimized')]:
        argv = [sys.executable, '-B', *flags, '-X', 'utf8', str(public / 'check_backend.py'), '--source', str(source), '--out', str(out / (label + '.json'))]
        if a.round == '20261011':
            argv += ['--pc', str(ROOT / 'PC')]
        command(label, argv)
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
    finally:
        if service is not None:
            service.terminate()
            service.wait(timeout=10)
            service.stdout.close()
        if service_log is not None:
            service_log.close()
    print('REPLAY', a.round, 'FAIL' if failed else 'PASS', 'PINNED_SOURCE NO_DEVICE_IO')
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
