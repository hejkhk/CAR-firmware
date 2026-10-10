"""Shared source snapshot enumeration; import never builds or writes files."""
from pathlib import Path
import hashlib

SOURCE_FOLDERS = ('F407Project', '103wit', '103arm', 'PC', 'tools')
SOURCE_SUFFIXES = {'.c', '.cpp', '.h', '.hpp', '.s', '.sct', '.uvprojx', '.ioc', '.py'}
EXCLUDED_PARTS = {'build', '__pycache__', 'release'}


def source_inputs(root):
    # 打包和验包必须枚举同一完整集合：新增/删除/改名也改变快照，不只检查旧清单。
    root = Path(root).resolve()
    result = {}
    for folder in SOURCE_FOLDERS:
        for p in sorted((root / folder).rglob('*')):
            if (p.is_file() and p.suffix.lower() in SOURCE_SUFFIXES and
                    not EXCLUDED_PARTS & set(p.relative_to(root).parts)):
                result[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return result
