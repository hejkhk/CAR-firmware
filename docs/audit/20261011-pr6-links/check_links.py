"""检查移到根PC的Markdown文档链接；只读文件，不启动设备。"""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import argparse
import re
import sys


RELATED_DOCUMENTS = (
    'F407Project/Bootloader/README-OTA-20261003.md',
    'F407Project/IMU联动与同步验收-20261003.md',
    'F407Project/PPS同步联动与验收-20261004.md',
    '103arm/103-2联动与验收-20261004.md',
    'docs/103-1新版PCB硬件检查清单-20261007.md',
    '103wit/README_模块使用.md',
)


def local_references(text):
    # 模块说明里的反引号PC启动路径/目录也按该文档目录解析。
    without_blocks = re.sub(r'```.*?```', '', text, flags=re.S)
    links = re.findall(r'\[[^\]\n]*\]\(([^)\n]+)\)', without_blocks)
    inline = [value for value in re.findall(r'`([^`\n]+)`', without_blocks)
              if value.endswith('.md') or re.fullmatch(r'(?:\.{1,2}[/\\])*PC(?:[/\\][^`\n]+)?', value)]
    for value in links + inline:
        value = value.strip().strip('<>').replace('\\', '/')
        parsed = urlsplit(value)
        if re.match(r"^[A-Za-z]:/", value):
            yield value
            continue
        if parsed.scheme or parsed.netloc or not parsed.path:
            continue
        yield unquote(parsed.path)


def check_document(root, document):
    errors = []
    count = 0
    text = document.read_text(encoding='utf-8')
    # 相邻工程文档可能用纯文本写启动入口，不能只检查Markdown语法。
    without_blocks = re.sub(r'```.*?```', '', text, flags=re.S)
    if re.search(r'103wit[/\\]PC[/\\](?:pc_vqf_module\.py|run_pc\.bat)', without_blocks):
        errors.append(f'{document.relative_to(root)}: obsolete PC entry: 103wit/PC')
    for reference in local_references(text):
        count += 1
        if re.match(r'^[A-Za-z]:[/\\]', reference):
            errors.append(f'{document.relative_to(root)}: absolute local link: {reference}')
            continue
        target = (document.parent / reference).resolve()
        # 仓库外同名文件即使存在，也不是可随克隆交付的目标。
        if not target.is_relative_to(root.resolve()):
            errors.append(f'{document.relative_to(root)}: outside repository: {reference}')
        elif 'PC' in Path(reference).parts and target != (root / 'PC').resolve() and not target.is_relative_to((root / 'PC').resolve()):
            # 旧模块内空目录/同名旧程序即使仍存在，也不是新的唯一入口。
            errors.append(f'{document.relative_to(root)}: not root PC entry: {reference}')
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
    # 启动/安装文档链是现行入口，不能因文件名带日期就忽略它们。
    for relative in RELATED_DOCUMENTS:
        document = root / relative
        if not document.is_file():
            print(f'LOCAL LINK FAIL: missing required installation document: {relative}')
            return 1
        documents.append(document)
    total = 0
    errors = []
    for document in documents:
        count, problems = check_document(root, document)
        total += count
        errors.extend(problems)
    if errors:
        print('LOCAL LINK FAIL: ' + '\n'.join(errors))
        return 1
    print(f'LOCAL LINK PASS: {len(documents)} PC/installation Markdown documents; {total} local references; repository targets exist; no obsolete PC entries')
    return 0


if __name__ == '__main__':
    sys.exit(main())
