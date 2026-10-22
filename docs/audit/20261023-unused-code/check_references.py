"""检查被移除入口在生产 Python 中的属性或精确字符串引用；不替代动态调用审查。"""
import ast
import json
from pathlib import Path
import subprocess

root = Path(__file__).resolve().parents[3]
removed = json.loads((Path(__file__).parent / 'REMOVED_FUNCTIONS.json').read_text(encoding='utf8'))
names = {item['function'] for item in removed}
paths = subprocess.check_output(['git', 'ls-files', '-z', 'PC', 'tools'], cwd=root).decode('utf8').split('\0')
hits = []
for name in paths:
    path = root / name
    if path.suffix != '.py' or 'test' in path.name:
        continue
    for node in ast.walk(ast.parse(path.read_text(encoding='utf-8-sig'))):
        if isinstance(node, ast.Attribute) and node.attr in names:
            hits.append((name, node.lineno, node.attr))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in names:
            hits.append((name, node.lineno, 'string:' + node.value))
print('REMAINING_ATTRIBUTE_OR_EXACT_STRING_REFERENCES', hits)
print('REMOVED_DEFINITIONS', len(removed), 'DEFINITION_BYTES', sum(x['bytes'] for x in removed))
raise SystemExit(bool(hits))
