"""检查移到根PC的Markdown文档链接；只读文件，不启动设备。"""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import argparse
import re
import sys


def local_references(text):
    # 同时覆盖可点击的Markdown链接及旧说明里的反引号.md路径。
    without_blocks = re.sub(r'```.*?```', '', text, flags=re.S)
    links = re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)', without_blocks)
    inline = re.findall(r'`([^`\n]+\.md)`', without_blocks)
    for value in links + inline:
        value = value.strip().strip('<>')
        parsed = urlsplit(value)
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        yield unquote(parsed.path)


def check_document(root, document):
    errors = []
    count = 0
    for reference in local_references(document.read_text(encoding='utf-8')):
        count += 1
        target = (document.parent / reference).resolve()
        # 仓库外同名文件即使存在，也不是可随克隆交付的目标。
        if not target.is_relative_to(root.resolve()):
            errors.append(f'{document.relative_to(root)}: outside repository: {reference}')
        elif not target.exists():
            errors.append(f'{document.relative_to(root)}: missing target: {reference}')
    return count, errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args(argv)
    root = args.root.resolve()
    documents = sorted((root / 'PC').glob('*.md'))
    if not documents:
        print('LOCAL LINK FAIL: no moved PC Markdown documents found')
        return 1
    total = 0
    errors = []
    for document in documents:
        count, problems = check_document(root, document)
        total += count
        errors.extend(problems)
    if errors:
        print('LOCAL LINK FAIL: ' + '\n'.join(errors))
        return 1
    print(f'LOCAL LINK PASS: {len(documents)} moved PC Markdown documents; {total} local references; repository targets exist')
    return 0


if __name__ == '__main__':
    sys.exit(main())
