"""Verify byte-identical initial import. After edits, use Git plus new release evidence."""
from pathlib import Path
import hashlib, json, sys

root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / 'docs/import/source_manifest.json').read_text(encoding='utf-8'))
bad = []
for item in manifest['files']:
    p = root / item['path']
    if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != item['sha256']:
        bad.append(item['path'])
if bad:
    print('IMPORT CHECK FAIL', len(bad), 'changed/missing baseline files')
    for name in bad:
        print(name)
    sys.exit(1)
print('IMPORT CHECK PASS', len(manifest['files']), 'files; original source bytes preserved')
