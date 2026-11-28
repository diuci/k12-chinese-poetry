#!/usr/bin/env python3
"""构建好词好句辅助内容：ciju/supplement/*.md → data/ciju-supplement.json。"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / 'ciju' / 'supplement'
OUTPUT = ROOT / 'data' / 'ciju-supplement.json'
SUMS = ROOT / 'data' / 'ciju-supplement-checksums.json'
EXPECTED = {'historyDays': 361, 'historyEvents': 671, 'solarTerms': 24, 'places': 172, 'blockPhrases': 17}


class SupplementError(ValueError):
    pass


def parse_document(path):
    text = path.read_text(encoding='utf-8')
    lines = text.splitlines()
    if not lines or lines[0].strip() != '---':
        raise SupplementError(f'{path.name}：缺少 frontmatter')
    try:
        end = lines.index('---', 1)
    except ValueError as exc:
        raise SupplementError(f'{path.name}：frontmatter 未闭合') from exc
    meta = {}
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        key, sep, value = raw.partition(':')
        if not sep:
            raise SupplementError(f'{path.name}：frontmatter 行缺少冒号')
        try:
            meta[key.strip()] = json.loads(value.strip())
        except json.JSONDecodeError as exc:
            raise SupplementError(f'{path.name}：frontmatter {key.strip()} 不是 JSON') from exc
    body = '\n'.join(lines[end + 1:])
    match = re.search(r'```json\s*\n([\s\S]*?)\n```', body)
    if not match:
        raise SupplementError(f'{path.name}：缺少 JSON 代码块')
    try:
        return meta, json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise SupplementError(f'{path.name}：JSON 代码块无效：{exc}') from exc


def validate(history, terms, gazetteer):
    errors = []
    days = history.get('days') if isinstance(history, dict) else None
    if not isinstance(days, dict):
        errors.append('历史上的今天缺少 days 对象')
        days = {}
    events = 0
    for key, items in days.items():
        if not re.fullmatch(r'(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])', key):
            errors.append(f'历史日期键非法：{key}')
        if not isinstance(items, list):
            errors.append(f'历史日期 {key} 不是数组')
            continue
        events += len(items)
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get('y'), int) or not str(item.get('t') or '').strip() or not str(item.get('d') or '').strip():
                errors.append(f'历史事件字段不完整：{key}')
    if not isinstance(terms, list):
        errors.append('二十四节气不是数组')
        terms = []
    term_ids = set()
    for term in terms:
        if not isinstance(term, dict) or not term.get('id') or not term.get('name'):
            errors.append('节气缺少 id/name')
            continue
        if term['id'] in term_ids:
            errors.append(f'节气 id 重复：{term["id"]}')
        term_ids.add(term['id'])
    places = gazetteer.get('places') if isinstance(gazetteer, dict) else None
    blocks = gazetteer.get('blockPhrases') if isinstance(gazetteer, dict) else None
    if not isinstance(places, list):
        errors.append('地名词典缺少 places 数组')
        places = []
    if not isinstance(blocks, list):
        errors.append('地名词典缺少 blockPhrases 数组')
        blocks = []
    place_ids = set()
    for place in places:
        if not isinstance(place, dict) or not place.get('id') or not place.get('name'):
            errors.append('地点缺少 id/name')
            continue
        if place['id'] in place_ids:
            errors.append(f'地点 id 重复：{place["id"]}')
        place_ids.add(place['id'])
        if not isinstance(place.get('lat'), (int, float)) or not isinstance(place.get('lng'), (int, float)):
            errors.append(f'地点坐标无效：{place["id"]}')
        if not isinstance(place.get('alias'), list) or any(not isinstance(a, str) or len(a) < 2 for a in place['alias']):
            errors.append(f'地点别名无效：{place["id"]}')
    counts = {'historyDays': len(days), 'historyEvents': events, 'solarTerms': len(terms), 'places': len(places), 'blockPhrases': len(blocks)}
    for key, expected in EXPECTED.items():
        if counts[key] != expected:
            errors.append(f'{key} 应为 {expected}，实得 {counts[key]}')
    return errors, counts


def build(root=ROOT):
    source_dir = root / 'ciju' / 'supplement'
    files = {
        'world-history': source_dir / 'world-history.md',
        'solar-terms': source_dir / 'solar-terms.md',
        'gazetteer': source_dir / 'gazetteer.md',
    }
    parsed = {}
    hashes = {}
    for key, path in files.items():
        if not path.exists():
            raise SupplementError(f'缺少内容源：{path}')
        parsed[key] = parse_document(path)
        hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    history = parsed['world-history'][1]
    terms = parsed['solar-terms'][1]
    gazetteer = parsed['gazetteer'][1]
    errors, counts = validate(history, terms, gazetteer)
    if errors:
        raise SupplementError('\n'.join(errors[:30]))
    payload = {
        'schemaVersion': 1,
        'contentVersion': 'ciju-supplement-md-v1',
        'counts': counts,
        'worldHistory': history,
        'solarTerms': terms,
        'gazetteer': gazetteer,
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    sums = json.dumps({'schemaVersion': 1, 'algorithm': 'sha256', 'sources': hashes}, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    return text, sums, payload


def write_if_changed(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != text.encode('utf-8'):
        path.write_bytes(text.encode('utf-8'))


def check(root=ROOT):
    text, sums, payload = build(root)
    problems = []
    for path, expected, label in [
        (root / 'data' / 'ciju-supplement.json', text, 'data/ciju-supplement.json'),
        (root / 'data' / 'ciju-supplement-checksums.json', sums, 'data/ciju-supplement-checksums.json'),
    ]:
        if not path.exists() or path.read_bytes() != expected.encode('utf-8'):
            problems.append(label + ' 与 Markdown 当场构建结果不一致')
    if problems:
        raise SupplementError('\n'.join(problems))
    print('[ciju-supplement] --check：派生产物与 Markdown 逐字节一致')
    return payload


def selftest():
    history = {'days': {'0101': [{'y': 2000, 't': '事件', 'd': '说明'}]}}
    terms = [{'id': 'lichun', 'name': '立春'}]
    gazetteer = {'places': [{'id': 'xihu', 'name': '西湖', 'lat': 30.2, 'lng': 120.1, 'alias': ['西湖']}], 'blockPhrases': ['彩云间']}
    errors, counts = validate(history, terms, gazetteer)
    if not errors or counts['historyEvents'] != 1:
        raise SupplementError('selftest：合法样本被误报')
    bad = {'days': {'bad': [{'y': None, 't': '', 'd': ''}]}}
    errors, _ = validate(bad, [], {'places': [], 'blockPhrases': []})
    if not errors:
        raise SupplementError('selftest：坏样本未被拦截')
    print('[ciju-supplement] selftest 通过')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--selftest', action='store_true')
    args = parser.parse_args()
    try:
        if args.selftest:
            selftest()
        elif args.check or not args.build:
            payload = check(ROOT)
            print('[ciju-supplement] counts=' + json.dumps(payload['counts'], ensure_ascii=False))
        else:
            text, sums, payload = build(ROOT)
            write_if_changed(ROOT / 'data' / 'ciju-supplement.json', text)
            write_if_changed(ROOT / 'data' / 'ciju-supplement-checksums.json', sums)
            print('[ciju-supplement] build: Markdown → data/ciju-supplement.json')
            print('[ciju-supplement] counts=' + json.dumps(payload['counts'], ensure_ascii=False))
    except (SupplementError, OSError, json.JSONDecodeError) as exc:
        print('[ciju-supplement] ERROR: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
