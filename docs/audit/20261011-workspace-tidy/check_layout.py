"""只读检查桌面407整理布局；可选逐文件核验本机归档，不启动设备。"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import stat

CORE_DIRS = {'F407Project', '103wit', '103arm', 'PC', 'docs', 'tools', '固件'}
CORE_FILES = {'.gitattributes', '.gitignore', 'AGENTS.md', 'CONTRIBUTING.md', 'README.md', '交接文档.md', '修改.md'}
OPTIONAL_DIRS = {'archive', 'validation_runs'}
ALLOWED = CORE_DIRS | CORE_FILES | OPTIONAL_DIRS | {'.git'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked_root_path(root):
    # 必须保留原始路径的每一级；resolve/abspath先消除junction或“..”会漏检。
    path = Path(root)
    if not path.is_absolute():
        path = Path.cwd() / path
    for entry in reversed((path, *path.parents)):
        reject_reparse(entry)
    require(path.is_dir(), 'root is not a directory: ' + str(path))
    return path.resolve()


def check_root(root):
    root = checked_root_path(root)
    for name in CORE_DIRS:
        entry = root / name
        if entry.exists() or entry.is_symlink(): reject_reparse(entry)
        require(entry.is_dir(), 'missing active directory: ' + name)
    for name in CORE_FILES:
        entry = root / name
        if entry.exists() or entry.is_symlink(): reject_reparse(entry)
        require(entry.is_file(), 'missing root entry: ' + name)
    for name in OPTIONAL_DIRS:
        entry = root / name
        try: entry.lstat()
        except FileNotFoundError: continue
        reject_reparse(entry)  # 不带--manifest也不能让资料或证据入口指向仓库外。
        require(entry.is_dir(), 'optional root is not a directory: ' + name)
    extras = sorted(p.name for p in root.iterdir() if p.name not in ALLOWED)
    require(not extras, 'unorganized root objects: ' + ', '.join(extras))
    return len(list(root.iterdir()))


def reject_reparse(path):
    # Python 3.10没有Path.is_junction；lstat保留Windows junction/reparse属性。
    attrs = getattr(path.lstat(), 'st_file_attributes', 0)
    require(not path.is_symlink() and not attrs & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400),
            'reparse point: ' + str(path))


def tree_record(path):
    entries, dirs = {}, []
    directory = path.is_dir()
    pending = [path]
    while pending:
        p = pending.pop()
        reject_reparse(p)
        if p.is_file():
            name = p.relative_to(path).as_posix() if directory else '.'
            entries[name] = {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
        elif p.is_dir():
            dirs.append(p.relative_to(path).as_posix())
            pending.extend(p.iterdir())
    record = {'files': entries, 'dirs': sorted(dirs)}
    canonical = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return record, hashlib.sha256(canonical).hexdigest()


def check_archives(root, manifest, expected=None):
    require(manifest.get('schema') == 1 and isinstance(manifest.get('moves'), list) and bool(manifest['moves']), 'invalid archive manifest')
    expected = json.loads(Path(__file__).with_name('MOVES.json').read_text(encoding='utf8')) if expected is None else expected
    sources = [row['source'] for row in manifest['moves']]
    require(len(sources) == len(set(sources)), 'duplicate original root object')
    require({r['source']: r for r in manifest['moves']} == {r['source']: r for r in expected['moves']},
            'archive manifest differs from committed move set')
    seen, total = set(), 0
    for row in manifest['moves']:
        source, destination = row['source'], row['destination']
        require(Path(source).name == source and source not in ALLOWED, 'invalid original root object: ' + source)
        require(source not in seen, 'duplicate original root object: ' + source)
        seen.add(source)
        require(destination.startswith('archive/') and Path(destination).name == source, 'invalid archive destination: ' + destination)
        require('..' not in Path(destination).parts, 'archive destination escapes workspace')
        p = root
        for part in Path(destination).parts:
            p = p / part
            if p.exists() or p.is_symlink(): reject_reparse(p)
        p = p.resolve()
        require(p.is_relative_to((root / 'archive').resolve()) and p.is_relative_to(root.resolve()), 'archive destination escapes workspace')
        require(p.exists() and not (root / source).exists(), 'archive missing or original path still present: ' + source)
        require(p.is_dir() == (row['kind'] == 'directory'), 'archive object type changed: ' + source)
        record, digest = tree_record(p)
        require(digest == row['tree_sha256'], 'archive hash mismatch: ' + source)
        require(len(record['files']) == row['files'] and sum(x['bytes'] for x in record['files'].values()) == row['bytes'], 'archive count/size mismatch: ' + source)
        total += row['files']
    return len(seen), total


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).parents[3])
    parser.add_argument('--manifest', type=Path, help='可选本机archive/INDEX.json；新克隆不要求存在本机资料')
    args = parser.parse_args(argv)
    try:
        root = checked_root_path(args.root)
        count = check_root(root)
        message = f'LAYOUT PASS: {count} root entries; active projects and root documents present; no scattered legacy objects'
        if args.manifest:
            path = args.manifest if args.manifest.is_absolute() else root / args.manifest
            require(path.resolve().is_relative_to(root), 'manifest outside workspace')
            objects, files = check_archives(root, json.loads(path.read_text(encoding='utf-8')))
            message += f'; archive {objects} objects / {files} files byte-identical'
        print(message)
        return 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print('LAYOUT FAIL: ' + str(exc))
        return 1


if __name__ == '__main__':
    sys.exit(main())
