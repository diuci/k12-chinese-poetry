#!/usr/bin/env python3
"""构建汉兜可复用词库：lexicon/*.md → data/lexicon.json。"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEXICON = ROOT / 'lexicon'
OUTPUT = ROOT / 'data' / 'lexicon.json'
EXPECTED = {'idioms': 26359, 'polyphones': 3401, 't2s': 2899}


def parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise ValueError('缺少 frontmatter')
    end = lines.index('---', 1)
    meta = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, _, value = line.partition(':')
        meta[key.strip()] = value.strip()
    return meta, '\n'.join(lines[end + 1:])


def fenced_block(body, language):
    match = re.search(r'```' + re.escape(language) + r'\s*\n([\s\S]*?)\n```', body)
    if not match:
        raise ValueError(f'缺少 {language} 代码块')
    return match.group(1)


def fenced_json(body):
    return json.loads(fenced_block(body, 'json'))


def build(root=ROOT):
    lexicon = root / 'lexicon'
    meta, body = parse_frontmatter((lexicon / 'idioms.md').read_text(encoding='utf-8'))
    idioms = [line.strip() for line in fenced_block(body, 'text').splitlines() if line.strip()]
    poly_meta, poly_body = parse_frontmatter((lexicon / 'polyphones.md').read_text(encoding='utf-8'))
    t2s_meta, t2s_body = parse_frontmatter((lexicon / 't2s.md').read_text(encoding='utf-8'))
    polyphones = fenced_json(poly_body)
    t2s = fenced_json(t2s_body)
    counts = {'idioms': len(idioms), 'polyphones': len(polyphones), 't2s': len(t2s)}
    for key, value in EXPECTED.items():
        if counts[key] != value:
            raise ValueError(f'{key} 数量应为 {value}，实得 {counts[key]}')
    if len(set(idioms)) != len(idioms):
        raise ValueError('成语词库存在重复项')
    payload = {
        'schemaVersion': 1,
        'contentVersion': 'handle-lexicon-md-v1',
        'counts': counts,
        'sources': {
            'idioms': meta.get('source'),
            'polyphones': poly_meta.get('source'),
            't2s': t2s_meta.get('source')
        },
        'rights': {'status': 'unverified', 'note': '源仓库未随数据提供逐条许可证明'},
        'idioms': idioms,
        'polyphones': polyphones,
        't2s': t2s
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    out = root / 'data' / 'lexicon.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding='utf-8')
    sums = {}
    for file in sorted(lexicon.glob('*.md')):
        normalized = file.read_bytes().replace(b'\r\n', b'\n')
        sums[file.name] = hashlib.sha256(normalized).hexdigest()
    (root / 'data' / 'lexicon-checksums.json').write_text(json.dumps(sums, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return payload


def check(root=ROOT):
    before = build(root)
    out = root / 'data' / 'lexicon.json'
    payload = json.loads(out.read_text(encoding='utf-8'))
    if payload != before:
        raise ValueError('派生产物不一致')
    return payload


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / 'lexicon').mkdir()
        idioms = [f'测试成语{i}' for i in range(EXPECTED['idioms'])]
        (root / 'lexicon/idioms.md').write_text('---\nid: x\nsource: test\n---\n\n# 词库\n\n```text\n' + '\n'.join(idioms) + '\n```\n', encoding='utf-8')
        poly = {f'字{i}': 'pin1' for i in range(EXPECTED['polyphones'])}
        t2s = {f'繁{i}': f'简{i}' for i in range(EXPECTED['t2s'])}
        for name, ident, data in [('polyphones', 'p', poly), ('t2s', 't', t2s)]:
            (root / f'lexicon/{name}.md').write_text(f'---\nid: {ident}\nsource: test\n---\n\n# {name}\n\n```json\n{json.dumps(data, ensure_ascii=False)}\n```\n', encoding='utf-8')
        first = build(root)
        sums_path = root / 'data' / 'lexicon-checksums.json'
        lf_sums = sums_path.read_text(encoding='utf-8')
        idioms_path = root / 'lexicon' / 'idioms.md'
        idioms_path.write_bytes(idioms_path.read_bytes().replace(b'\r\n', b'\n').replace(b'\n', b'\r\n'))
        second = check(root)
        if sums_path.read_text(encoding='utf-8') != lf_sums:
            raise ValueError('自检失败：CRLF 改变了校验和')
        if first != second or first['counts'] != EXPECTED:
            raise ValueError('自检失败')
    print('[lexicon] 自检通过')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--selftest', action='store_true')
    args = parser.parse_args()
    if args.selftest:
        selftest()
        return 0
    payload = check(ROOT) if args.check else build(ROOT)
    print('[lexicon] ' + json.dumps(payload['counts'], ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
