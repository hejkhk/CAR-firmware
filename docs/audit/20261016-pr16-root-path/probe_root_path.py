"""真实Windows junction复现根入口漏洞；夹具仅在407/validation_runs内。"""
from pathlib import Path
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile


def probe(source, expected):
    active = Path(__file__).resolve().parents[3]
    checker = source / 'docs/audit/20261011-workspace-tidy/check_layout.py'
    spec = importlib.util.spec_from_file_location('root_probe_checker', checker)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    codes = {}
    with tempfile.TemporaryDirectory(dir=active / 'validation_runs', prefix='root_probe_') as temp:
        work = Path(temp)
        target = work / 'target'
        target.mkdir()
        for name in mod.CORE_DIRS:
            (target / name).mkdir()
        for name in mod.CORE_FILES:
            (target / name).write_text('# fixture', encoding='utf8')
        dest = target / 'docs/audit/20261011-workspace-tidy/check_layout.py'
        dest.parent.mkdir(parents=True)
        shutil.copyfile(checker, dest)
        alias = work / 'alias'
        cp = subprocess.run(['cmd', '/c', 'mklink', '/J', str(alias), str(target)], capture_output=True)
        if cp.returncode:
            raise RuntimeError(repr(cp.stdout + cp.stderr))
        try:
            for name, args, cwd in (
                ('explicit_root', [str(checker), '--root', str(alias)], active),
                ('default_from_file', [str(alias / dest.relative_to(target))], active),
                ('relative_root', [str(checker), '--root', 'alias'], work),
            ):
                cp = subprocess.run([sys.executable, '-B', '-X', 'utf8', *args], cwd=cwd, capture_output=True, text=True)
                codes[name] = cp.returncode
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    mod.check_root(alias)
                    codes['direct_check_root'] = 0
                except ValueError:
                    codes['direct_check_root'] = 1
        finally:
            os.rmdir(alias)  # 只移除已知junction自身；不递归操作目标。
    want = 0 if expected == 'baseline' else 1
    if set(codes.values()) != {want}:
        raise AssertionError(codes)
    print(json.dumps(codes, sort_keys=True))
    print(expected.upper() + '_ROOT_PATH_BEHAVIOR_CONFIRMED')


if __name__ == '__main__':
    probe(Path(sys.argv[1]), sys.argv[2])
