#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""好词好句 Markdown 真源迁移、构建与独立校验。

只使用 Python 标准库。Excel 是迁移输入，ciju/**/*.md 是后续唯一真源。
不读取 poems/，也不把古诗文的 public-domain 规则套到本数据集。

用法：
    python tools/ciju.py --migrate   # Excel → Markdown（只新建，不覆盖）
    python tools/ciju.py --build     # Markdown → data/ciju.json + checksums
    python tools/ciju.py --check     # 只校验并比对派生产物，不写盘
    python tools/ciju.py --selftest
"""

import argparse
import copy
import datetime
import hashlib
import json
import posixpath
import re
import sys
import tempfile
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
CIJU_DIR = ROOT / 'ciju'
DATA_DIR = ROOT / 'data'
DEFAULT_XLSX = CIJU_DIR / 'archive' / '词句数据.xlsx'
JSON_PATH = DATA_DIR / 'ciju.json'
SUMS_PATH = DATA_DIR / 'ciju-checksums.json'
REPORT_PATH = DATA_DIR / 'ciju-migration.json'
DEDUPE_RULES_PATH = CIJU_DIR / 'dedupe-rules.json'
DEDUPE_REPORT_PATH = DATA_DIR / 'ciju-dedupe.json'
SOURCE_NAME = '词句数据.xlsx'
SOURCE_SHA256 = 'd948dc3a5ba79d2007b36892391251d1c056236c82e4238c412bc1a756994b33'
SOURCE_FINGERPRINT = '5811cbd6287af15c'
CONTENT_VERSION = 'ciju-md-v2-dedupe'
SCHEMA_VERSION = 1

EXPECTED = {
    'pieces': 11392, 'scenes': 272, 'moods': 123, 'places': 178,
    'authors': 1114, 'works': 3049, 'authorProfiles': 492, 'groups': 12,
}
EXPECTED_COMPOSITION = {'classic': 6069, 'modern': 4113, 'world': 1210}
EXPECTED_QUALITY = {
    'noTranslation': 75, 'noNote': 0, 'noScene': 0,
    'noWork': 3583, 'worldNoOriginal': 217, 'thinScenes20': 17,
}
EXPECTED_DEDUPED = {
    'pieces': 11340, 'scenes': 272, 'moods': 122, 'places': 178,
    'authors': 1114, 'works': 3049, 'authorProfiles': 492, 'groups': 12,
}
EXPECTED_DEDUPED_COMPOSITION = {'classic': 6028, 'modern': 4105, 'world': 1207}
EXPECTED_DEDUPED_QUALITY = {
    'noTranslation': 64, 'noNote': 0, 'noScene': 0,
    'noWork': 3582, 'worldNoOriginal': 215, 'thinScenes20': 17,
}

# 与 ciju-site/build/util.mjs 的归一口径一致；复制后迁移工具不依赖站点仓。
AUTHOR_ALIAS = {
    '荀况': '荀子', '庄周': '庄子', '《诗经》': '诗经', '孔丘': '孔子',
    '李耳': '老子', '孟轲': '孟子', '陶潜': '陶渊明', '苏东坡': '苏轼',
    '纳兰容若': '纳兰性德', '诸葛孔明': '诸葛亮', '韩非子': '韩非',
    '无名氏': '佚名', '赫尔曼·黑塞': '黑塞',
    '豪尔赫·路易斯·博尔赫斯': '博尔赫斯', '勒内·笛卡尔': '笛卡尔',
    '托马斯·爱迪生': '爱迪生', '圣雄甘地': '甘地',
    '本杰明·富兰克林': '富兰克林', '乔治·萧伯纳': '萧伯纳',
    'A.A.米尔恩': '米尔恩', '阿尔弗雷德·丁尼生': '丁尼生',
    '维克多·雨果': '雨果', '玛丽·居里': '居里夫人',
    'F.斯科特·菲茨杰拉德': '菲茨杰拉德', '约翰·邓恩': '约翰·多恩',
    '罗伯特·勃朗宁': '勃朗宁', '汉斯·克里斯蒂安·安徒生': '安徒生',
    '巴勃罗·毕加索': '毕加索', '释迦牟尼(谚语)': '释迦牟尼',
    '阿甘正传': '电影《阿甘正传》',
}
AUTHOR_SLUG_TABLE = {
    '李白': 'libai', '杜甫': 'dufu', '苏轼': 'sushi', '辛弃疾': 'xinqiji',
    '李清照': 'liqingzhao', '白居易': 'baijuyi', '王维': 'wangwei',
    '李商隐': 'lishangyin', '杜牧': 'dumu', '陆游': 'luyou',
    '王安石': 'wanganshi', '欧阳修': 'ouyangxiu', '柳永': 'liuyong',
    '晏殊': 'yanshu', '晏几道': 'yanjidao', '范仲淹': 'fanzhongyan',
    '孟浩然': 'menghaoran', '王勃': 'wangbo', '刘禹锡': 'liuyuxi',
    '韩愈': 'hanyu', '陶渊明': 'taoyuanming', '曹操': 'caocao',
    '屈原': 'quyuan', '张若虚': 'zhangruoxu', '王昌龄': 'wangchangling',
    '岑参': 'censhen', '高适': 'gaoshi', '李煜': 'liyu',
    '纳兰性德': 'nalanxingde', '龚自珍': 'gongzizhen', '杨慎': 'yangshen',
    '文天祥': 'wentianxiang', '于谦': 'yuqian', '郑燮': 'zhengxie',
    '王之涣': 'wangzhihuan', '崔颢': 'cuihao', '张继': 'zhangji',
    '贺知章': 'hezhizhang', '柳宗元': 'liuzongyuan', '元稹': 'yuanzhen',
    '秦观': 'qinguan', '周敦颐': 'zhoudunyi', '朱熹': 'zhuxi',
    '黄庭坚': 'huangtingjian', '张孝祥': 'zhangxiaoxiang',
    '蒋捷': 'jiangjie', '姜夔': 'jiangkui', '吴文英': 'wuwenying',
    '马致远': 'mazhiyuan', '关汉卿': 'guanhanqing', '曹雪芹': 'caoxueqin',
    '孔子': 'kongzi', '孟子': 'mengzi', '老子': 'laozi', '庄子': 'zhuangzi',
    '荀子': 'xunzi', '司马迁': 'simaqian', '诸葛亮': 'zhugeliang',
    '王羲之': 'wangxizhi', '刘勰': 'liuxie', '鲁迅': 'luxun',
    '朱自清': 'zhuziqing', '沈从文': 'shencongwen', '汪曾祺': 'wangzengqi',
    '木心': 'muxin', '钱钟书': 'qianzhongshu', '杨绛': 'yangjiang',
    '林语堂': 'linyutang', '张爱玲': 'zhangailing', '席慕蓉': 'ximurong',
    '余光中': 'yuguangzhong', '海子': 'haizi', '北岛': 'beidao',
    '顾城': 'gucheng', '徐志摩': 'xuzhimo', '戴望舒': 'daiwangshu',
    '穆旦': 'mudan', '史铁生': 'shitiesheng', '路遥': 'luyao',
    '王小波': 'wangxiaobo', '三毛': 'sanmao', '毛泽东': 'maozedong',
    '梁启超': 'liangqichao', '王国维': 'wangguowei', '胡适': 'hushi',
    '冯友兰': 'fengyoulan', '费孝通': 'feixiaotong', '丰子恺': 'fengzikai',
    '老舍': 'laoshe', '巴金': 'bajin', '茅盾': 'maodun', '冰心': 'bingxin',
    '梁实秋': 'liangshiqiu', '周作人': 'zhouzuoren', '陈寅恪': 'chenyinke',
}
CLASSIC_DYN = {
    '先秦', '春秋', '战国', '秦', '汉', '西汉', '东汉', '新', '三国', '魏',
    '蜀', '吴', '晋', '西晋', '东晋', '南北朝', '南朝', '北朝', '北魏',
    '后秦', '前秦', '十六国', '南齐', '北齐', '梁', '陈', '隋', '唐',
    '初唐', '盛唐', '中唐', '晚唐', '五代', '五代十国', '宋', '北宋',
    '南宋', '辽', '金', '西夏', '元', '明', '清', '汉乐府', '乐府',
    '近代', '魏晋', '周', '西周', '东周', '南朝梁', '南朝宋', '唐宋', '北周',
}
FOLK_TYPES = {
    '诗经', '儒家经典', '佛经', '道经', '兵书', '医典', '蒙学', '贤文',
    '古籍杂纂', '古诗十九首', '乐府民歌', '无名氏古诗', '农谚', '民谚',
    '谚语', '外国谚语', '节令时序语', '楹联', '小说戏曲', '祝颂贺语',
    '题赠书信语', '网络流行语', '歌词', '现代格言', '现代无名短句',
}
FOLK_FALLBACK = '现代无名短句'
FOLK_MAP = [
    (r'五灯会元|指月录|景德传灯录|传灯录|坛经|佛|华严|楞严|圆觉|无量寿|地藏|法句|维摩诘|百喻|金刚|法华|金光明|心经|陀罗尼|楞伽|药师|禅门', '佛经'),
    (r'太上感应|清静经|太公家教|阴符|道藏|道德经|南华|抱朴子', '道经'),
    (r'黄帝|素问|灵枢|伤寒|本草|神农|千金方|医宗', '医典'),
    (r'孝经|论语|孟子|大学|中庸|儒家|礼记|尚书|周易|易经|左传|仪礼|周礼', '儒家经典'),
    (r'三十六计|孙子|六韬|尉缭|兵略|兵法|司马法|吴子', '兵书'),
    (r'百家姓|千字文|三字经|弟子规|蒙学|幼学|声律启蒙', '蒙学'),
    (r'增广贤文|名贤集|昔时贤文|警世贤文|贤文', '贤文'),
    (r'古诗十九首', '古诗十九首'),
    (r'诗经|周南|召南|邶风|鄘风|卫风|王风|郑风|齐风|魏风|唐风|秦风|陈风|桧风|曹风|豳风|小雅|大雅|周颂|鲁颂|商颂|蒹葭|关雎|采薇|桃夭|木瓜|静女|柏舟|淇奥|鹿鸣|鹤鸣|蓼莪', '诗经'),
    (r'恪遵宪度|七十二候|节气|^立春$|^冬至$|^清明$', '节令时序语'),
    (r'楹联|联语|寿联|春联|对联|门联', '楹联'),
    (r'金瓶梅|水浒|西游|三国演义|红楼|杂剧|粜米|朝天子|元曲|散曲|戏文|话本|喻世|警世通言|醒世|拍案', '小说戏曲'),
    (r'木兰诗|十五从军征|越人歌|敦煌曲子|乐府|陌上桑|孔雀东南飞|敕勒歌|西洲曲|长歌行|古艳歌|^江南$|民歌|格萨尔|采莲', '乐府民歌'),
    (r'金缕衣|送别诗|题咏|绝弦|化用|无名氏', '无名氏古诗'),
    (r'山海经|焚书|抄本|杂纂|类书', '古籍杂纂'),
    (r'农谚', '农谚'), (r'民谚|医谚', '民谚'),
    (r'法国谚语|英文谚语|外国谚语|西班牙谚语|日本谚语', '外国谚语'),
    (r'谚语|^谚$', '谚语'), (r'歌词', '歌词'),
    (r'格言|名言|箴言', '现代格言'), (r'网络|心灵鸡汤', '网络流行语'),
]
PROVERB_LIST = [
    ('农谚', ['瑞雪兆丰年', '一分耕耘一分收获', '种瓜得瓜种豆得豆', '谷雨前后种瓜点豆', '清明前后种瓜点豆',
              '人误地一时', '地误人一年', '庄稼一枝花', '头伏萝卜二伏菜', '白露早寒露迟', '九九加一九', '麦收三月雨',
              '冬吃萝卜夏吃姜', '雷打惊蛰前', '一场秋雨一场寒', '天上鱼鳞斑', '蚂蚁搬家蛇过道', '燕子低飞要下雨',
              '朝霞不出门', '立秋雨绵绵', '麦盖三层被', '有钱难买五月旱', '六月连阴吃饱饭', '枣发芽种棉花',
              '柳毛开花点豆', '谷雨栽早秧', '小满芝麻芒种谷', '寒露两旁看早麦', '霜降摘柿子', '立秋十天遍地黄',
              '小暑大暑', '小寒大寒冷成冰团', '小雪不冷大雪不寒', '处暑不出头', '惊蛰春雷响', '寒露不摘棉',
              '芒种不种', '过了惊蛰节', '小满江河满', '小满不满', '白露身不露', '谷雨前后']),
    ('民谚', ['千里之行始于足下', '冰冻三尺非一日之寒', '磨刀不误砍柴工', '百闻不如一见', '实践出真知',
              '水涨船高', '众人拾柴火焰高', '三个臭皮匠', '吃一堑长一智', '良药苦口', '近水楼台先得月',
              '天下无难事', '只要功夫深', '路遥知马力', '远亲不如近邻', '患难见真情', '严师出高徒', '真金不怕火炼',
              '公说公有理', '在家千日好', '人心齐泰山移', '有理走遍天下', '听君一席话', '世上无难事', '一寸光阴一寸金',
              '失败是成功之母', '滴水穿石', '书到用时方恨少', '少壮不努力', '活到老学到老', '行行出状元', '玉不琢不成器',
              '学如逆水行舟', '满招损谦受益', '己所不欲', '滴水之恩', '船到桥头', '车到山前', '身体是革命的本钱',
              '此处不留爷', '一分钱一分货', '多个朋友多条路', '人靠衣装', '好事多磨', '水到渠成', '铁杵磨成针',
              '留得青山在', '一口吃不成', '万事开头难', '不听老人言', '远水解不了', '亡羊补牢', '临阵磨枪',
              '巧妇难为', '众口难调', '三十年河东', '山不转水不转', '人往高处走', '前人栽树', '笨鸟先飞',
              '勤能补拙', '熟能生巧', '有志者事竟成', '条条大路', '机会总是留给', '久病成医', '病来如山倒',
              '忠言逆耳', '知足常乐', '一年之计', '一日之计', '吃亏是福', '难得糊涂', '无巧不成书',
              '不怕慢就怕站', '艺高人胆大', '好汉不提当年勇']),
]
STRIP_PUNCT_RE = re.compile(r'[\s，。、？！；：""\'\'‘’“”（）()《》·—…\-.,!?;:]')
JIEQI_RE = re.compile(r'立春|雨水|惊蛰|春分|清明|谷雨|立夏|小满|芒种|夏至|小暑|大暑|立秋|处暑|白露|秋分|寒露|霜降|立冬|小雪|大雪|冬至|小寒|大寒|三伏|头伏|末伏|数九|九九|梅雨|节气|物候')
JIERI_RE = re.compile(r'春节|除夕|元宵|上元|寒食|端午|七夕|中元|中秋|重阳|腊八|小年|新春|守岁|龙抬头|花朝')
ZHU_RE = re.compile(r'^(愿|祝|敬祝|恭祝|惟愿|但愿|恭贺|谨祝)|愿你|愿君|愿我们|愿有|愿此|祝你|祝君|万事胜意|岁岁平安|岁岁如意|平安喜乐|长命百岁|福如东海|寿比南山|新年快乐|生日快乐|新春快乐|恭喜发财|前程似锦|一路顺风|一帆风顺|心想事成|年年有余|喜乐安宁')
SHUXIN_RE = re.compile(r'见字如面|见信如晤|纸短情长|展信|此致|顺颂|尺素|临别赠言|赠君|赠你|明信片|寄给|写信|信笺|信封|留言簿|手写信')
GEYAN_RE = re.compile(r'(不是.{0,14}而是|才是|就是|所谓|真正的|与其.{0,14}不如|越.{0,10}越|之所以|在于|取决于|意味着|重要的是|最好的|最难的|学会|记得|别忘|不必|不妨|不要|莫要|试着|允许|接受|保持|方得|方能|才能|方可|便是|即是|是一种|是一场|是一门|是最|命运|自由|成长|成熟|清醒|格局|意义|尊严|习惯|态度|勇气|选择|遗憾|值得|人生|生活|世界|时间)')
NET_RE = re.compile(r'(心灵鸡汤|鸡汤|逆袭|佛系|内卷|躺平|躺赢|破防|社畜|打工人|绝绝子|凡尔赛|显眼包|多巴胺|人间清醒|社恐|社牛|摸鱼|划水|搬砖|奥利给|天花板|网红|嘴替|家人们|集美|泰裤辣|尊嘟|精神状态|emo|yyds|栓Q|打Call|上分|听我说|尾款人|工具人|小镇做题家|松弛感|种草|安利|吃瓜|翻车|摆烂|爷青回|干饭)')
PLAIN_RE = re.compile(r'[，。！？；：、"\'（）《》〈〉…—·,.!?;:"\'()\[\]\s]')


class CijuError(Exception):
    pass


def js_hash(value):
    """复现 JavaScript 的 charCodeAt + DJB2（按 UTF-16 code unit）。"""
    data = str(value).encode('utf-16-le')
    h = 5381
    for i in range(0, len(data), 2):
        h = ((h << 5) + h + int.from_bytes(data[i:i + 2], 'little')) & 0xffffffff
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    if h == 0:
        return '0'
    out = ''
    while h:
        h, remainder = divmod(h, 36)
        out = digits[remainder] + out
    return out


def norm_text(value):
    return STRIP_PUNCT_RE.sub('', str(value or ''))


def dedupe_key(value):
    return STRIP_PUNCT_RE.sub('', unicodedata.normalize('NFKC', str(value or '')).casefold())


def load_dedupe_rules():
    if not DEDUPE_RULES_PATH.exists():
        return {'version': 1, 'merge': [], 'tagMerge': [], 'recommendationExclude': []}
    try:
        rules = json.loads(DEDUPE_RULES_PATH.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise CijuError('去重规则无法读取：' + str(exc)) from exc
    if not isinstance(rules, dict) or rules.get('version') != 1:
        raise CijuError('ciju/dedupe-rules.json：version 必须为 1')
    for key in ['merge', 'tagMerge', 'recommendationExclude']:
        if not isinstance(rules.get(key, []), list):
            raise CijuError('ciju/dedupe-rules.json：' + key + ' 必须是数组')
    return rules


def piece_variant(piece, reason):
    keys = ['id', 'text', 'author', 'work', 'era', 'translation', 'note', 'original', 'source']
    return {'reason': reason, **{key: copy.deepcopy(piece.get(key)) for key in keys}}


def merge_piece(primary, alias, reason):
    for field in ['scenes', 'moods', 'places']:
        values = list(primary.get(field) or [])
        for value in alias.get(field) or []:
            if value not in values:
                values.append(value)
        primary[field] = values
    primary.setdefault('variants', []).append(piece_variant(alias, reason))
    primary.setdefault('merged_sources', []).append(copy.deepcopy(alias.get('source')))


def apply_dedupe(model):
    rules = load_dedupe_rules()
    before = {kind: len(model[kind]) for kind in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']}
    audit = {'schemaVersion': 1, 'rulesVersion': rules.get('version'), 'before': before,
             'merges': [], 'containment': [], 'tagMerges': [], 'recommendationExcluded': []}

    for rule in rules.get('tagMerge', []):
        kind = rule.get('kind')
        if kind not in ['scenes', 'moods', 'places']:
            raise CijuError('去重规则 tagMerge.kind 无效：' + repr(kind))
        index = {record['id']: record for record in model[kind]}
        primary = index.get(rule.get('primary'))
        if not primary:
            raise CijuError('去重规则找不到主标签：' + str(rule.get('primary')))
        removed = []
        for alias_id in rule.get('aliases', []):
            alias = index.get(alias_id)
            if not alias:
                raise CijuError('去重规则找不到别名标签：' + alias_id)
            primary.setdefault('aliases', [])
            if alias_id not in primary['aliases']:
                primary['aliases'].append(alias_id)
            primary.setdefault('merged_sources', []).append(copy.deepcopy(alias.get('source')))
            removed.append(alias_id)
        removed_set = set(removed)
        model[kind] = [record for record in model[kind] if record['id'] not in removed_set]
        field = {'scenes': 'scenes', 'moods': 'moods', 'places': 'places'}[kind]
        for piece in model['pieces']:
            values = list(piece.get(field) or [])
            merged = []
            for value in values:
                merged.append(primary['id'] if value in removed_set else value)
            piece[field] = list(dict.fromkeys(merged))
        audit['tagMerges'].append({'kind': kind, 'primary': primary['id'], 'aliases': removed,
                                   'reason': rule.get('reason', '')})

    pieces = {piece['id']: piece for piece in model['pieces']}
    for rule in rules.get('merge', []):
        primary = pieces.get(rule.get('primary'))
        if not primary:
            raise CijuError('去重规则找不到主词句：' + str(rule.get('primary')))
        for alias_id in rule.get('aliases', []):
            alias = pieces.get(alias_id)
            if not alias:
                raise CijuError('去重规则找不到重复词句：' + alias_id)
            reason = rule.get('reason', '人工确认的近似重复')
            merge_piece(primary, alias, reason)
            del pieces[alias_id]
            audit['merges'].append({'primary': primary['id'], 'alias': alias_id, 'reason': reason})

    groups = {}
    for piece in pieces.values():
        if not piece.get('work'):
            continue
        groups.setdefault((piece.get('author'), piece.get('work')), []).append(piece)
    removed_ids = set()
    for (author, work), group in groups.items():
        keyed = [(piece, dedupe_key(piece.get('text'))) for piece in group]
        keepers = [(piece, key) for piece, key in keyed if not any(
            other_key != key and len(other_key) >= 4 and other_key in key
            for _, other_key in keyed
        )]
        if not keepers:
            continue
        for piece, key in keyed:
            if any(piece['id'] == keeper['id'] for keeper, _ in keepers):
                continue
            targets = [(keeper, keeper_key) for keeper, keeper_key in keepers if keeper_key in key]
            if not targets:
                continue
            reason = '同作者同作品的节选与扩写，保留短句主条'
            for keeper, _ in targets:
                merge_piece(keeper, piece, reason)
            removed_ids.add(piece['id'])
            audit['containment'].append({'primary': [keeper['id'] for keeper, _ in targets],
                                         'alias': piece['id'], 'author': author, 'work': work,
                                         'reason': reason})
    for piece_id in removed_ids:
        del pieces[piece_id]

    for rule in rules.get('recommendationExclude', []):
        piece = pieces.get(rule.get('id'))
        if not piece:
            raise CijuError('推荐排除规则找不到词句：' + str(rule.get('id')))
        piece['recommendationEligible'] = False
        audit['recommendationExcluded'].append({'id': piece['id'], 'reason': rule.get('reason', '')})

    model['pieces'] = sorted(pieces.values(), key=lambda piece: (piece.get('source', {}).get('row', 0), piece['id']))
    audit['after'] = {kind: len(model[kind]) for kind in before}
    audit['removedPieces'] = before['pieces'] - len(model['pieces'])
    return audit


def char_len(value):
    return len(PLAIN_RE.sub('', str(value or '')).encode('utf-16-le')) // 2


def slugify(name):
    if not name:
        return 'unknown'
    if name in AUTHOR_SLUG_TABLE:
        return AUTHOR_SLUG_TABLE[name]
    if all(0x20 <= ord(ch) <= 0x7e for ch in name):
        slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
        if slug:
            return slug
    return 'x' + js_hash(name)


def split_ids(value):
    return [x for x in re.split(r'[，,、\s]+', str(value or '')) if x]


def as_str(value):
    return '' if value is None else str(value).strip()


def nullable(value):
    value = as_str(value)
    return value or None


def origin_of(original, era):
    if original:
        return 'world'
    if era in CLASSIC_DYN:
        return 'classic'
    if re.search(r'现代|当代', era or ''):
        return 'modern'
    return 'world' if era else 'modern'


def era_of(author, origin, dynasty):
    dynasty = dynasty or ''
    if re.search(r'近代|现代|当代', dynasty):
        return '近现代'
    if origin == 'world':
        return '外国'
    if re.search(r'先秦|春秋|战国|周|西周|东周', dynasty):
        return '先秦'
    if re.search(r'秦|汉|西汉|东汉|三国|魏|蜀|吴|晋|西晋|东晋|南北朝|南朝|北朝|北魏|南齐|北齐|梁|陈|魏晋|南朝梁|南朝宋|十六国|前秦|后秦|北周', dynasty):
        return '汉魏六朝'
    if re.search(r'隋|唐|初唐|盛唐|中唐|晚唐|五代|五代十国', dynasty):
        return '隋唐'
    if re.search(r'宋|北宋|南宋|辽|金|西夏', dynasty):
        return '两宋'
    if re.search(r'元|明|清', dynasty):
        return '元明清'
    return '未知' if not dynasty else '其他'


def folk_type_of(author, work, text):
    if author != '佚名':
        return ''
    work = work or ''
    for pattern, kind in FOLK_MAP:
        if re.search(pattern, work):
            return kind
    bare = STRIP_PUNCT_RE.sub('', text or '')
    for kind, phrases in PROVERB_LIST:
        for phrase in phrases:
            if STRIP_PUNCT_RE.sub('', phrase) in bare:
                return kind
    if JIEQI_RE.search(text or '') or JIERI_RE.search(text or ''):
        return '节令时序语'
    if ZHU_RE.search(text or ''):
        return '祝颂贺语'
    if SHUXIN_RE.search(text or ''):
        return '题赠书信语'
    if NET_RE.search(text or ''):
        return '网络流行语'
    if GEYAN_RE.search(text or ''):
        return '现代格言'
    return FOLK_FALLBACK


def normalize_author(raw_author, work, text, era):
    raw = as_str(raw_author)
    author = '佚名' if re.fullmatch(r'[—-]+', raw) else (AUTHOR_ALIAS.get(raw, raw) or '佚名')
    if author in {'常用表达', '现代常用语', FOLK_FALLBACK}:
        author = '佚名'
    if author == '佚名':
        # 源站 folkTypeOf 实际只接收 a/w/t；这里保持同样口径，不按朝代补造分类。
        kind = folk_type_of(author, work, text)
        if kind:
            author = kind
    return author


def source_ref(sheet, row):
    return {'workbook': SOURCE_NAME, 'sheet': sheet, 'row': row}


def rights_unverified(*parts):
    return {part: 'unverified' for part in parts}


def xml_q(name):
    return '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}' + name


def col_index(ref):
    letters = re.match(r'[A-Z]+', ref or 'A').group(0)
    value = 0
    for ch in letters:
        value = value * 26 + ord(ch) - 64
    return value - 1


def cell_value(cell, shared):
    kind = cell.get('t')
    if kind == 'inlineStr':
        return ''.join(t.text or '' for t in cell.iter(xml_q('t')))
    node = cell.find(xml_q('v'))
    value = '' if node is None or node.text is None else node.text
    if kind == 's':
        return shared[int(value)]
    if kind == 'b':
        return 'TRUE' if value == '1' else 'FALSE'
    return value


def read_xlsx_tables(path, wanted):
    """读取 OOXML 工作表；支持 sharedStrings / inlineStr / 缓存公式值。"""
    with zipfile.ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read('xl/workbook.xml'))
        rels = ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))
        rel_map = {r.get('Id'): r.get('Target') for r in rels}
        shared = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            root = ET.fromstring(archive.read('xl/sharedStrings.xml'))
            shared = [''.join(t.text or '' for t in si.iter(xml_q('t'))) for si in root]
        tables = {}
        rel_ns = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
        for sheet in workbook.find(xml_q('sheets')):
            name = sheet.get('name')
            if name not in wanted:
                continue
            target = rel_map[sheet.get(rel_ns)]
            member = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join('xl', target))
            root = ET.fromstring(archive.read(member))
            rows = []
            for row in root.iter(xml_q('row')):
                values = {}
                automatic = 0
                for cell in row.iter(xml_q('c')):
                    index = col_index(cell.get('r')) if cell.get('r') else automatic
                    automatic = index + 1
                    values[index] = cell_value(cell, shared)
                if values:
                    width = max(values) + 1
                    rows.append([values.get(i, '') for i in range(width)])
            tables[name] = rows
    missing = set(wanted) - set(tables)
    if missing:
        raise CijuError('Excel 缺工作表：' + '、'.join(sorted(missing)))
    return tables


def table_records(rows, sheet):
    if not rows:
        raise CijuError('Excel 工作表为空：' + sheet)
    headers = [as_str(x) for x in rows[0]]
    if any(not h for h in headers) or len(set(headers)) != len(headers):
        raise CijuError('Excel 表头有空值或重复：' + sheet)
    records = []
    for index, row in enumerate(rows[1:], start=2):
        if not any(as_str(x) for x in row):
            continue
        record = {h: as_str(row[i]) if i < len(row) else '' for i, h in enumerate(headers)}
        record['_row'] = index
        records.append(record)
    return records


def source_model(xlsx_path):
    if not xlsx_path.is_file():
        raise CijuError('找不到迁移源 Excel：' + str(xlsx_path))
    digest = hashlib.sha256(xlsx_path.read_bytes()).hexdigest()
    if digest != SOURCE_SHA256:
        raise CijuError('Excel SHA-256 与定稿源不一致；拒绝静默迁移另一份数据')
    names = ['大类', '场景', '心情', '词句', '地点', '作品原文', '作者信息']
    tables = read_xlsx_tables(xlsx_path, names)
    records = {name: table_records(tables[name], name) for name in names}

    groups = [{'id': as_str(r['id']), 'name': as_str(r['名称']), 'tag': nullable(r['标签']),
               'source': source_ref('大类', r['_row']), 'license': None,
               'rights': rights_unverified('metadata')}
              for r in records['大类'] if as_str(r['id'])]
    group_names = {g['id']: g['name'] for g in groups}
    scenes = [{'id': as_str(r['id']), 'group': as_str(r['大类id']), 'group_name': group_names.get(as_str(r['大类id']), ''),
               'name': as_str(r['名称']), 'description': nullable(r['描述']),
               'keywords': split_ids(r['关键词']), 'source': source_ref('场景', r['_row']),
               'license': None, 'rights': rights_unverified('description', 'metadata')}
              for r in records['场景'] if as_str(r['id'])]
    moods = [{'id': as_str(r['id']), 'name': as_str(r['名称']), 'description': nullable(r['描述']),
              'source': source_ref('心情', r['_row']), 'license': None,
              'rights': rights_unverified('description', 'metadata')}
             for r in records['心情'] if as_str(r['id'])]
    places = [{'id': as_str(r['id']), 'name': as_str(r['名称']), 'description': nullable(r['描述']),
               'source': source_ref('地点', r['_row']), 'license': None,
               'rights': rights_unverified('description', 'metadata')}
              for r in records['地点'] if as_str(r['id'])]

    # 作品原文只用于确认作品条目存在和取底本元数据；原文与档位绝不进入模型。
    works_by_name = {}
    for r in records['作品原文']:
        name, original = as_str(r['作品名']), as_str(r['原文'])
        if not name or not original:
            continue
        works_by_name[name] = {
            'id': js_hash(name), 'name': name, 'author': nullable(r['作者']),
            'source_edition': nullable(r['底本来源']), 'note': nullable(r['备注']),
            'source': source_ref('作品原文', r['_row']), 'license': None,
            'rights': rights_unverified('metadata', 'note'),
        }
    works = sorted(works_by_name.values(), key=lambda x: x['id'])

    profiles_by_name = {}
    for r in records['作者信息']:
        name = as_str(r['作者'])
        if not name:
            continue
        profiles_by_name[name] = {
            'id': js_hash(name), 'name': name, 'dynasty': nullable(r['朝代']),
            'years': nullable(r['生卒年']), 'courtesy_name': nullable(r['字号']),
            'home': nullable(r['籍贯']), 'description': nullable(r['简介']),
            'aliases': nullable(r['别名']), 'source': source_ref('作者信息', r['_row']),
            'license': None, 'rights': rights_unverified('description', 'metadata'),
        }
    profiles = sorted(profiles_by_name.values(), key=lambda x: x['id'])

    group_ids = {g['id'] for g in groups}
    scene_ids = {s['id'] for s in scenes}
    mood_ids = {m['id'] for m in moods}
    place_ids = {p['id'] for p in places}
    seen = {}
    pieces = []
    warnings = []
    for r in records['词句']:
        text = as_str(r['正文'])
        if not text:
            warnings.append('词句第 %d 行缺正文，已跳过' % r['_row'])
            continue
        s_raw = list(dict.fromkeys(split_ids(r['场景id'])))
        m_raw = list(dict.fromkeys(split_ids(r['心情id'])))
        p_raw = list(dict.fromkeys(split_ids(r['地点id'])))
        s_list, m_list, p_list = [], list(dict.fromkeys(x for x in m_raw if x in mood_ids)), list(dict.fromkeys(x for x in p_raw if x in place_ids))
        for value in s_raw:
            if value in scene_ids:
                s_list.append(value)
            elif value in mood_ids:
                if value not in m_list:
                    m_list.append(value)
            elif value in place_ids:
                if value not in p_list:
                    p_list.append(value)
            elif value in group_ids:
                warnings.append('词句第 %d 行把大类 %s 当场景，已忽略' % (r['_row'], value))
            else:
                warnings.append('词句第 %d 行有未知场景 %s' % (r['_row'], value))
        for value in m_raw:
            if value in mood_ids:
                continue
            if value in scene_ids:
                if value not in s_list:
                    s_list.append(value)
            elif value in place_ids:
                if value not in p_list:
                    p_list.append(value)
            else:
                warnings.append('词句第 %d 行有未知心情 %s' % (r['_row'], value))
        key = norm_text(text)
        if key in seen:
            kept = seen[key]
            for field, values in [('scenes', s_list), ('moods', m_list), ('places', p_list)]:
                for value in values:
                    if value not in kept[field]:
                        kept[field].append(value)
            warnings.append('词句第 %d 行与第 %d 行正文重复，标签已合并' % (r['_row'], kept['source']['row']))
            continue
        if not s_list:
            warnings.append('词句第 %d 行没有有效场景' % r['_row'])
        era = as_str(r['年代国别'])
        original = nullable(r['外文原句'])
        author = normalize_author(r['作者'], as_str(r['作品']), text, era)
        work = nullable(r['作品'])
        ref = source_ref('词句', r['_row'])
        work_meta = works_by_name.get(work or '')
        if work_meta:
            ref['work_id'] = work_meta['id']
            if work_meta['source_edition']:
                ref['work_edition'] = work_meta['source_edition']
        piece = {
            'id': js_hash(key), 'text': text, 'author': author, 'work': work, 'era': era,
            'translation': nullable(r['白话']), 'note': nullable(r['怎么用']),
            'scenes': s_list, 'moods': m_list, 'places': p_list, 'source': ref,
            'license': None, 'rights': rights_unverified('text', 'translation', 'note', 'original'),
            'original': original,
        }
        pieces.append(piece)
        seen[key] = piece
    return {
        'pieces': pieces, 'groups': groups, 'scenes': scenes, 'moods': moods,
        'places': places, 'works': works, 'authorProfiles': profiles,
        'warnings': warnings,
    }


def doc_relpath(kind, record):
    return 'ciju/%s/%s/%s.md' % (kind, record['id'][:2], record['id'])


def render_piece(record):
    lines = ['---']
    for key, value in record.items():
        lines.append('%s: %s' % (key, json.dumps(value, ensure_ascii=False, separators=(',', ':'))))
    lines.extend(['---', '', '# ' + record['text'], '', '## 出处', '',
                  ' · '.join(x for x in [record['author'], record['work'], record['era']] if x), ''])
    if record.get('note'):
        lines.extend(['## 怎么用', '', record['note'], ''])
    if record.get('translation'):
        lines.extend(['## 白话', '', record['translation'], ''])
    if record.get('original'):
        lines.extend(['## 外文原句', '', record['original'], ''])
    return '\n'.join(lines)


def render_taxonomy(kind, record):
    lines = ['---']
    for key, value in record.items():
        lines.append('%s: %s' % (key, json.dumps(value, ensure_ascii=False, separators=(',', ':'))))
    title = record.get('name') or record.get('id')
    lines.extend(['---', '', '# ' + title, ''])
    if kind == 'groups':
        if record.get('tag'):
            lines.extend(['> 标签：' + record['tag'], ''])
    elif kind in {'scenes', 'moods', 'places'}:
        if record.get('description'):
            lines.extend(['## 描述', '', record['description'], ''])
        if kind == 'scenes' and record.get('keywords'):
            lines.extend(['## 关键词', '', '、'.join(record['keywords']), ''])
    elif kind == 'author-profiles':
        lines.append('## 档案')
        lines.append('')
        for key, label in [('dynasty', '朝代'), ('years', '生卒年'), ('courtesy_name', '字号'),
                           ('home', '籍贯'), ('aliases', '别名')]:
            if record.get(key):
                lines.append('- %s：%s' % (label, record[key]))
        if record.get('description'):
            lines.extend(['', '## 简介', '', record['description']])
        lines.append('')
    elif kind == 'works':
        lines.extend(['## 出处元数据', ''])
        for key, label in [('author', '作者'), ('source_edition', '底本来源')]:
            if record.get(key):
                lines.append('- %s：%s' % (label, record[key]))
        if record.get('note'):
            lines.extend(['', '## 备注', '', record['note']])
        lines.append('')
    return '\n'.join(lines)


def documents_from_model(model):
    documents = {}
    for kind in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']:
        directory = 'author-profiles' if kind == 'authorProfiles' else kind
        for record in model[kind]:
            rel = doc_relpath(directory, record)
            text = render_piece(record) if kind == 'pieces' else render_taxonomy(directory, record)
            documents[rel] = text
    return documents


def parse_document(text, rel):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != '---':
        raise CijuError(rel + '：首行应为 ---')
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == '---'), None)
    if end is None:
        raise CijuError(rel + '：frontmatter 未闭合')
    record = {}
    for number, raw in enumerate(lines[1:end], start=2):
        if not raw.strip():
            continue
        match = re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)\s*[\r\n]*', raw)
        if not match:
            raise CijuError('%s：frontmatter 第 %d 行不是单行 JSON 值' % (rel, number))
        key, value = match.groups()
        if key in record:
            raise CijuError(rel + '：frontmatter 键重复 ' + key)
        try:
            record[key] = json.loads(value)
        except json.JSONDecodeError as exc:
            raise CijuError('%s：frontmatter %s 不是合法 JSON：%s' % (rel, key, exc)) from exc
    return record, ''.join(lines[end + 1:])


def load_markdown():
    if not CIJU_DIR.is_dir():
        raise CijuError('找不到 ciju/ Markdown 真源')
    model = {kind: [] for kind in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']}
    source_hashes = {}
    recognized = set()
    for kind in model:
        directory_name = 'author-profiles' if kind == 'authorProfiles' else kind
        directory = CIJU_DIR / directory_name
        if not directory.is_dir():
            raise CijuError('缺少真源目录 ciju/' + directory_name)
        for path in sorted(directory.rglob('*.md')):
            rel = path.relative_to(ROOT).as_posix()
            recognized.add(rel)
            raw = path.read_bytes()
            record, body = parse_document(raw.decode('utf-8'), rel)
            expected_rel = doc_relpath(directory_name, record)
            if rel != expected_rel:
                raise CijuError('%s：路径应为 %s' % (rel, expected_rel))
            rendered = render_piece(record) if kind == 'pieces' else render_taxonomy(directory_name, record)
            # render_* 的前半是 frontmatter；只比较正文，避免把扩展字段误判为过期。
            expected_body = rendered.split('\n---\n', 1)[1]
            if body != expected_body:
                raise CijuError(rel + '：正文与 frontmatter 不一致，请重跑迁移或同步正文')
            model[kind].append(record)
            source_hashes[rel] = hashlib.sha256(raw).hexdigest()
    all_md = {p.relative_to(ROOT).as_posix() for p in CIJU_DIR.rglob('*.md')
              if not p.relative_to(ROOT).as_posix().startswith('ciju/supplement/')}
    extra = sorted(all_md - recognized)
    if extra:
        raise CijuError('ciju/ 有未登记 Markdown：' + '、'.join(extra[:10]))
    if DEDUPE_RULES_PATH.exists():
        source_hashes[DEDUPE_RULES_PATH.relative_to(ROOT).as_posix()] = hashlib.sha256(DEDUPE_RULES_PATH.read_bytes()).hexdigest()
    return model, source_hashes


def rights_errors(piece, profiles_by_name, this_year):
    ident = piece.get('id', '?')
    license_value = piece.get('license')
    rights = piece.get('rights')
    if not isinstance(rights, dict):
        return [ident + '：缺 rights 扩展元数据']
    if license_value is None:
        allowed = {'unverified', 'restricted', 'permission-required', 'not-applicable'}
        problems = []
        for part in ['text', 'translation', 'note']:
            if rights.get(part) not in allowed:
                problems.append(ident + '：license 为空时 rights.' + part + ' 必须明确为未核验/受限')
        return problems
    if license_value == 'public-domain':
        problems = []
        if rights.get('text') != 'public-domain':
            problems.append(ident + '：license 声明公有领域，但 rights.text 未确认')
        evidence = rights.get('evidence')
        if not isinstance(evidence, dict) or not as_str(evidence.get('basis')) or not as_str(evidence.get('jurisdiction')):
            problems.append(ident + '：公有领域声明缺 basis/jurisdiction 证据')
        elif evidence.get('jurisdiction') == 'CN':
            died = evidence.get('authorDied')
            era_end = evidence.get('authorEraEnd')
            year = died if isinstance(died, int) and not isinstance(died, bool) else (era_end if isinstance(era_end, int) and not isinstance(era_end, bool) else None)
            if year is None:
                problems.append(ident + '：中国公有领域声明缺 authorDied/authorEraEnd')
            elif year > this_year - 50:
                problems.append(ident + '：中国作者卒年/年代上限仍在保护期内')
        return problems
    return [ident + '：暂不支持直接套用 license=' + repr(license_value) + '，请补 rights 状态与证据']


def validate_model(model, this_year=None, deduped=False):
    this_year = this_year or datetime.date.today().year
    expected_counts = EXPECTED_DEDUPED if deduped else EXPECTED
    expected_composition = EXPECTED_DEDUPED_COMPOSITION if deduped else EXPECTED_COMPOSITION
    expected_quality = EXPECTED_DEDUPED_QUALITY if deduped else EXPECTED_QUALITY
    errors, warnings = [], []
    for kind, expected in expected_counts.items():
        if kind == 'authors':
            continue  # 作者数由 pieces 的归一 slug 派生，下面单独核验。
        actual = len(model[kind])
        if actual != expected:
            errors.append('%s 计数 %d，定稿基线要求 %d' % (kind, actual, expected))
    indexes = {}
    for kind in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']:
        index = {}
        for record in model[kind]:
            ident = record.get('id')
            if not isinstance(ident, str) or not re.fullmatch(r'[a-z0-9]+', ident or ''):
                errors.append(kind + '：id 非法 ' + repr(ident))
                continue
            if ident in index:
                errors.append(kind + '：id 重复 ' + ident)
            index[ident] = record
        indexes[kind] = index
    profiles_by_name = {r['name']: r for r in model['authorProfiles'] if r.get('name')}
    for kind in ['groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']:
        for record in model[kind]:
            if any(key in record for key in ['text', 'original_text', 'full_text', 'content', 'body', 'game', 'games']):
                errors.append(kind + '/' + str(record.get('id')) + '：含被禁的原文/游戏字段')
    seen_source_rows = set()
    for kind in model:
        for record in model[kind]:
            ref = record.get('source')
            if not isinstance(ref, dict) or ref.get('workbook') != SOURCE_NAME or not isinstance(ref.get('row'), int):
                errors.append(kind + '/' + str(record.get('id')) + '：source 无法回指 Excel')
            else:
                marker = (ref.get('sheet'), ref['row'])
                if marker in seen_source_rows:
                    errors.append('%s：source 行重复 %s!%s' % (kind, marker[0], marker[1]))
                seen_source_rows.add(marker)
            if record.get('license') is None and not isinstance(record.get('rights'), dict):
                errors.append(kind + '/' + str(record.get('id')) + '：license 为空但无 rights')
    for record in model['pieces']:
        ident = record.get('id', '?')
        text = record.get('text')
        if not isinstance(text, str) or not text.strip():
            errors.append(ident + '：正文为空或类型错误')
            continue
        if ident != js_hash(norm_text(text)):
            errors.append(ident + '：id 与正文规范化哈希不一致')
        if not isinstance(record.get('author'), str) or not record['author']:
            errors.append(ident + '：缺作者出处元数据')
        for field in ['scenes', 'moods', 'places']:
            values = record.get(field)
            if not isinstance(values, list) or any(not isinstance(x, str) for x in values):
                errors.append(ident + '：' + field + ' 必须是字符串数组')
                continue
            if len(values) != len(set(values)):
                errors.append(ident + '：' + field + ' 有重复引用')
            index = indexes['scenes' if field == 'scenes' else ('moods' if field == 'moods' else 'places')]
            for value in values:
                if value not in index:
                    errors.append(ident + '：' + field + ' 引用不存在的 ' + value)
        if not record.get('scenes'):
            errors.append(ident + '：没有有效场景')
        if any(key in record for key in ['game', 'games', 'full_text', 'work_text']):
            errors.append(ident + '：含被禁的游戏/作品全文字段')
        errors.extend(rights_errors(record, profiles_by_name, this_year))
    for scene in model['scenes']:
        if scene.get('group') not in indexes['groups']:
            errors.append('场景 ' + str(scene.get('id')) + '：大类引用不存在')
        group = indexes['groups'].get(scene.get('group'))
        if group and scene.get('group_name') != group.get('name'):
            errors.append('场景 ' + str(scene.get('id')) + '：大类名与大辞典不一致')
    composition = Counter(origin_of(p.get('original'), p.get('era')) for p in model['pieces'])
    if dict(composition) != expected_composition:
        errors.append('来源构成与定稿不一致：' + repr(dict(composition)))
    authors = {}
    for piece in model['pieces']:
        slug = slugify(piece.get('author'))
        if slug not in authors:
            authors[slug] = {'slug': slug, 'name': piece['author'], 'count': 0,
                             'era': era_of(piece['author'], origin_of(piece.get('original'), piece.get('era')), piece.get('era')),
                             'folk': piece['author'] in FOLK_TYPES}
        authors[slug]['count'] += 1
    if len(authors) != expected_counts['authors']:
        errors.append('作者计数 %d，定稿基线要求 %d' % (len(authors), expected_counts['authors']))
    if len({w.get('name') for w in model['works']}) != expected_counts['works']:
        errors.append('作品元数据名称计数与定稿不一致')
    scene_uses = Counter(s for p in model['pieces'] for s in p.get('scenes', []))
    quality = {
        'noTranslation': sum(not p.get('translation') for p in model['pieces']),
        'noNote': sum(not p.get('note') for p in model['pieces']),
        'noScene': sum(not p.get('scenes') for p in model['pieces']),
        'noWork': sum(not p.get('work') for p in model['pieces']),
        'worldNoOriginal': sum(origin_of(p.get('original'), p.get('era')) == 'world' and not p.get('original') for p in model['pieces']),
        'thinScenes20': sum(scene_uses[s['id']] < 20 for s in model['scenes']),
    }
    if quality != expected_quality:
        errors.append('质量指标与定稿不一致：' + repr(quality))
    unverified = sum(p.get('license') is None for p in model['pieces'])
    if unverified:
        warnings.append('%d 条词句的原文/译文/用法说明版权状态未核验；未声明公有领域' % unverified)
    author_list = sorted(authors.values(), key=lambda x: (-x['count'], x['slug']))
    return errors, warnings, {'authors': author_list, 'composition': dict(composition), 'quality': quality, 'rightsUnverified': unverified}


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def build_payload(model, stats):
    core = {kind: model[kind] for kind in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']}
    fingerprint = hashlib.sha256(canonical_json(core).encode('utf-8')).hexdigest()[:16]
    counts = {kind: len(model[kind]) for kind in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']}
    counts['authors'] = len(stats['authors'])
    quality = dict(stats['quality'])
    quality['rightsUnverified'] = stats['rightsUnverified']
    return {
        'schemaVersion': SCHEMA_VERSION, 'contentVersion': CONTENT_VERSION,
        'sourceFingerprint': SOURCE_FINGERPRINT, 'fingerprint': fingerprint,
        'counts': counts, 'composition': stats['composition'], 'quality': quality,
        'policies': {'workTexts': False, 'games': False, 'publicDomainByDefault': False},
        'authors': stats['authors'], **core,
    }


def build_checksums(model, payload, source_hashes):
    pieces = {p['id']: hashlib.sha256(canonical_json(p).encode('utf-8')).hexdigest() for p in model['pieces']}
    collections = {kind: hashlib.sha256(canonical_json(model[kind]).encode('utf-8')).hexdigest()
                   for kind in ['groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']}
    return {
        'schemaVersion': SCHEMA_VERSION, 'algorithm': 'sha256',
        'dataset': payload['fingerprint'], 'sources': source_hashes,
        'pieces': pieces, 'collections': collections,
    }


def migration_report(model, stats):
    return {
        'schemaVersion': SCHEMA_VERSION,
        'source': {'workbook': SOURCE_NAME, 'sha256': SOURCE_SHA256, 'fingerprint': SOURCE_FINGERPRINT,
                   'sheetRows': {k: EXPECTED[k] for k in ['pieces', 'groups', 'scenes', 'moods', 'places', 'works', 'authorProfiles']}},
        'baseline': {'counts': EXPECTED, 'composition': EXPECTED_COMPOSITION, 'quality': EXPECTED_QUALITY,
                     'dedupedCounts': EXPECTED_DEDUPED, 'dedupedComposition': EXPECTED_DEDUPED_COMPOSITION,
                     'dedupedQuality': EXPECTED_DEDUPED_QUALITY},
        'mappings': {
            'pieces': {'id': 'normalized-text djb2 UTF-16 hash', 'text': '正文', 'author': '作者（沿用源站别名/佚名归类）',
                       'work': '作品', 'era': '年代国别', 'translation': '白话', 'note': '怎么用',
                       'scenes': '场景id', 'moods': '心情id', 'places': '地点id', 'original': '外文原句',
                       'source': '工作簿/工作表/行号 + 精确匹配作品的底本来源', 'license': '源无许可字段，置 null',
                       'rights': '扩展元数据：各部分均 unverified'},
            'works': {'name': '作品名', 'author': '作者', 'source_edition': '底本来源', 'note': '备注'},
            'authorProfiles': {'name': '作者', 'dynasty': '朝代', 'years': '生卒年', 'courtesy_name': '字号',
                               'home': '籍贯', 'description': '简介', 'aliases': '别名'},
            'taxonomy': {'groups': '大类.id/名称/标签', 'scenes': '场景.id/大类id/名称/描述/关键词；大类名由大类表回填',
                         'moods': '心情.id/名称/描述', 'places': '地点.id/名称/描述'},
        },
        'excluded': [
            {'sheet': '作品原文', 'field': '原文', 'reason': '定稿要求好词好句不再发布作品原文；只保留作品名/作者/底本元数据'},
            {'sheet': '作品原文', 'field': '档位', 'reason': 'full/para/ctx 是已下线原文栏目的发布策略，不迁移'},
            {'sheet': '说明', 'field': '*', 'reason': '源工作簿说明页不是内容实体，不复制为文档'},
            {'scope': 'ciju-site games', 'field': '*', 'reason': '定稿要求不再发布游戏；目标仓不生成游戏数据或逻辑'},
        ],
        'unmappedFields': [],
        'rights': {'piecesLicenseNull': stats['rightsUnverified'], 'publicDomainDeclarations': 0,
                   'rule': '不按 classical origin 或朝代推定公有领域；近现代/外国/古典一律保留未核验状态，声明公有领域须逐条证据'},
        'risks': [
            '源 Excel 没有正文、译文、用法说明、作者简介和分类描述的许可/授权字段，发布前须逐项确权。',
            '3049 条作品只保留出处元数据；源底本说明不等于词句正文的逐字版本证据。',
            '外文原句与译文的来源、译者及保护期未记录，不能按中文古诗文公版规则处理。',
            'Markdown 后续编辑后 --migrate 会发现与定稿 Excel 不一致并拒绝覆盖；--build/--check 只以 Markdown 为准。',
        ],
        'policies': {'workTexts': False, 'games': False},
    }


def json_blob(value, newline=False):
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + ('\n' if newline else '')


def write_generated(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != content.encode('utf-8'):
        path.write_bytes(content.encode('utf-8'))


def output_status(payload, checksums):
    print('[ciju] counts=' + canonical_json(payload['counts']))
    print('[ciju] composition=' + canonical_json(payload['composition']))
    print('[ciju] quality=' + canonical_json(payload['quality']))
    print('[ciju] fingerprint=' + payload['fingerprint'])
    print('[ciju] jsonBytes=%d checksumBytes=%d markdownSources=%d' % (
        len(json_blob(payload).encode('utf-8')), len(json_blob(checksums).encode('utf-8')), len(checksums['sources'])))


def verify_existing_documents(documents):
    """迁移前先核对已有真源；只返回问题，绝不覆盖用户编辑。"""
    existing = set()
    mismatches = []
    if CIJU_DIR.exists():
        for path in CIJU_DIR.rglob('*.md'):
            rel = path.relative_to(CIJU_DIR.parent).as_posix()
            if rel.startswith('ciju/supplement/'):
                continue
            existing.add(rel)
            if rel not in documents:
                mismatches.append(rel + '：目标仓有、定稿源没有')
            elif path.read_bytes() != documents[rel].encode('utf-8'):
                mismatches.append(rel + '：与定稿 Excel 不一致；未覆盖')
    return existing, mismatches


def migrate(source):
    model = source_model(source)
    documents = documents_from_model(model)
    errors, warnings, stats = validate_model(model)
    if errors:
        raise CijuError('源数据校验失败：\n  - ' + '\n  - '.join(errors[:30]))
    existing, mismatches = verify_existing_documents(documents)
    if mismatches:
        raise CijuError('Markdown 校验失败（未写入任何文件）：\n  - ' + '\n  - '.join(mismatches[:30]))
    created = 0
    for rel, text in sorted(documents.items()):
        path = ROOT / rel
        if rel in existing:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open('x', encoding='utf-8', newline='\n') as handle:
                handle.write(text)
            created += 1
        except FileExistsError as exc:
            raise CijuError('迁移期间出现同名文件，拒绝覆盖：' + rel) from exc
    # 构建必须从刚落盘的 Markdown 读取，而不是复用 Excel 模型。
    markdown_model, source_hashes = load_markdown()
    dedupe_audit = apply_dedupe(markdown_model)
    errors, warnings, stats = validate_model(markdown_model, deduped=True)
    if errors:
        raise CijuError('Markdown 构建校验失败：\n  - ' + '\n  - '.join(errors[:30]))
    payload = build_payload(markdown_model, stats)
    checksums = build_checksums(markdown_model, payload, source_hashes)
    write_generated(JSON_PATH, json_blob(payload))
    write_generated(SUMS_PATH, json_blob(checksums))
    write_generated(REPORT_PATH, json_blob(migration_report(markdown_model, stats), newline=True))
    write_generated(DEDUPE_REPORT_PATH, json_blob(dedupe_audit, newline=True))
    print('[ciju] migrate: created=%d verifiedExisting=%d' % (created, len(existing)))
    for warning in warnings:
        print('[ciju] WARN ' + warning)
    output_status(payload, checksums)


def build(check_only):
    model, source_hashes = load_markdown()
    dedupe_audit = apply_dedupe(model)
    errors, warnings, stats = validate_model(model, deduped=True)
    if errors:
        raise CijuError('ciju 校验失败：\n  - ' + '\n  - '.join(errors[:50]))
    payload = build_payload(model, stats)
    checksums = build_checksums(model, payload, source_hashes)
    payload_blob, sums_blob = json_blob(payload), json_blob(checksums)
    if check_only:
        problems = []
        for path, blob, label in [(JSON_PATH, payload_blob, 'data/ciju.json'), (SUMS_PATH, sums_blob, 'data/ciju-checksums.json')]:
            if not path.exists():
                problems.append(label + ' 不存在')
            elif path.read_bytes() != blob.encode('utf-8'):
                problems.append(label + ' 与 Markdown 当场构建结果不一致')
        if not REPORT_PATH.exists():
            problems.append('data/ciju-migration.json 不存在')
        else:
            try:
                report = json.loads(REPORT_PATH.read_text(encoding='utf-8'))
                if report.get('source', {}).get('sha256') != SOURCE_SHA256 or report.get('baseline', {}).get('counts') != EXPECTED:
                    problems.append('data/ciju-migration.json 与定稿源/基线不一致')
            except (OSError, json.JSONDecodeError) as exc:
                problems.append('data/ciju-migration.json 无法读取：' + str(exc))
        if not DEDUPE_REPORT_PATH.exists():
            problems.append('data/ciju-dedupe.json 不存在')
        elif DEDUPE_REPORT_PATH.read_bytes() != json_blob(dedupe_audit, newline=True).encode('utf-8'):
            problems.append('data/ciju-dedupe.json 与当场去重结果不一致')
        if problems:
            raise CijuError('--check 失败：\n  - ' + '\n  - '.join(problems))
        print('[ciju] --check：派生产物与 Markdown 逐字节一致，未写入')
    else:
        write_generated(JSON_PATH, payload_blob)
        write_generated(SUMS_PATH, sums_blob)
        write_generated(REPORT_PATH, json_blob(migration_report(model, stats), newline=True))
        write_generated(DEDUPE_REPORT_PATH, json_blob(dedupe_audit, newline=True))
        print('[ciju] build: Markdown → data/ciju.json + data/ciju-checksums.json + data/ciju-dedupe.json')
    for warning in warnings:
        print('[ciju] WARN ' + warning)
    output_status(payload, checksums)


def selftest():
    global CIJU_DIR
    tried = 0

    def must(condition, message):
        nonlocal tried
        tried += 1
        if not condition:
            raise CijuError('selftest：' + message)

    must(js_hash(norm_text('会当凌绝顶，一览众山小。')) == '1ykc1n4', 'DJB2/UTF-16 id 口径漂移')
    must(slugify('李白') == 'libai' and slugify('现代无名短句') == 'x1cz1dh3', '作者 slug 口径漂移')
    must(slugify('周敦颐') == 'zhoudunyi', '周敦颐 slug 与源站不一致')
    must(char_len('所有了不起，都从“我先试试”开始。') == 15, '字数口径误删中文弯引号')
    must(normalize_author('苏东坡', '望岳', '会当凌绝顶。', '唐') == '苏轼', '作者别名未归一')
    must(normalize_author('佚名', '', '瑞雪兆丰年。', '现代') == '农谚', '佚名农谚未归类')
    must(normalize_author('佚名', '', '一句无特征佚名古诗。', '唐') == '现代无名短句', '佚名分类未沿用源站实际口径')
    must(origin_of(None, '近代') == 'classic' and origin_of('To be, or not to be.', '英国') == 'world', '来源构成口径漂移')

    record = {'id': 'abc', 'text': '测试句。', 'author': '测试作者', 'work': None, 'era': '现代',
              'translation': '含 "引号" 与换行\n第二行', 'note': None, 'scenes': [], 'moods': [], 'places': [],
              'source': source_ref('词句', 2), 'license': None,
              'rights': rights_unverified('text', 'translation', 'note', 'original'), 'original': None}
    rendered = render_piece(record)
    parsed, body = parse_document(rendered, 'pieces/ab/abc.md')
    must(parsed == record, 'frontmatter JSON 往返丢字段或改值')
    must('## 白话\n\n含 "引号" 与换行\n第二行' in body, '正文 sections 未生成')

    modern_unknown = dict(record, id='modern')
    must(rights_errors(modern_unknown, {}, 2026) == [], '近现代未核验内容被错误要求公版')
    foreign_unknown = dict(record, id='foreign', original='Foreign quote', era='英国')
    must(rights_errors(foreign_unknown, {}, 2026) == [], '外国引文被错误套用中国公版规则')
    classic_false_pd = dict(record, id='classicpd', license='public-domain', rights={'text': 'public-domain'})
    must(rights_errors(classic_false_pd, {}, 2026), '古典公版声明无证据却放行')
    recent_pd = dict(record, id='recentpd', license='public-domain',
                     rights={'text': 'public-domain', 'evidence': {'basis': '作者卒年', 'jurisdiction': 'CN', 'authorDied': 1999}})
    must(rights_errors(recent_pd, {}, 2026), '保护期内作者被误判公版')
    expired_pd = dict(record, id='expiredpd', license='public-domain',
                      rights={'text': 'public-domain', 'evidence': {'basis': '作者卒年', 'jurisdiction': 'CN', 'authorDied': 1976}})
    must(rights_errors(expired_pd, {}, 2026) == [], '有证据的届满公版声明被误杀')

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / 'fixture.xlsx'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="词句" sheetId="1" r:id="rId1"/></sheets></workbook>')
            archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
            archive.writestr('xl/sharedStrings.xml', '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>正文</t></si><si><r><t>测</t></r><r><t>试</t></r></si></sst>')
            archive.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>作者</t></is></c></row><row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2" t="inlineStr"><is><t>佚名</t></is></c><c r="C2"><v>2</v></c></row></sheetData></worksheet>')
        rows = read_xlsx_tables(path, ['词句'])['词句']
        must(rows == [['正文', '作者'], ['测试', '佚名', '2']], 'OOXML shared/inline/普通单元格读取错误')

        original_dir = CIJU_DIR
        try:
            CIJU_DIR = Path(temp) / 'ciju'
            rel = doc_relpath('pieces', record)
            docs = {rel: rendered}
            existing, mismatches = verify_existing_documents(docs)
            must(not existing and not mismatches, '空真源迁移前检查误报')
            target = CIJU_DIR.parent / rel
            target.parent.mkdir(parents=True)
            target.write_bytes(rendered.encode('utf-8'))
            existing, mismatches = verify_existing_documents(docs)
            must(existing == {rel} and not mismatches, '一致 Markdown 迁移前检查误报')
            target.write_bytes(rendered.replace('# 测试句。', '# 用户编辑。', 1).encode('utf-8'))
            existing, mismatches = verify_existing_documents(docs)
            must(len(mismatches) == 1 and '# 用户编辑。' in target.read_text(encoding='utf-8'), '迁移会覆盖已有 Markdown 编辑')
        finally:
            CIJU_DIR = original_dir

    with tempfile.TemporaryDirectory() as temp:
        rules_path = Path(temp) / 'dedupe-rules.json'
        rules_path.write_text(json.dumps({
            'version': 1,
            'merge': [{'primary': 'short', 'aliases': ['near'], 'reason': '测试近似重复'}],
            'tagMerge': [{'kind': 'moods', 'primary': 'calm', 'aliases': ['quiet'], 'reason': '测试同义心情'}],
            'recommendationExclude': [{'id': 'short', 'reason': '测试推荐降权'}]
        }, ensure_ascii=False), encoding='utf-8')
        old_rules = DEDUPE_RULES_PATH
        try:
            globals()['DEDUPE_RULES_PATH'] = rules_path
            fixture = {
                'pieces': [
                    {'id': 'short', 'text': '此心安处是吾乡。', 'author': '苏轼', 'work': '定风波', 'era': '宋',
                     'translation': None, 'note': None, 'original': None, 'scenes': [], 'moods': ['quiet'], 'places': [],
                     'source': {'workbook': SOURCE_NAME, 'sheet': '词句', 'row': 1}, 'license': None,
                     'rights': {'text': 'unverified', 'translation': 'unverified', 'note': 'unverified', 'original': 'unverified'}},
                    {'id': 'long', 'text': '试问岭南应不好，却道：此心安处是吾乡。', 'author': '苏轼', 'work': '定风波', 'era': '宋',
                     'translation': None, 'note': None, 'original': None, 'scenes': [], 'moods': [], 'places': [],
                     'source': {'workbook': SOURCE_NAME, 'sheet': '词句', 'row': 2}, 'license': None,
                     'rights': {'text': 'unverified', 'translation': 'unverified', 'note': 'unverified', 'original': 'unverified'}},
                    {'id': 'near', 'text': '此心安处是吾家。', 'author': '苏轼', 'work': '定风波', 'era': '宋',
                     'translation': None, 'note': None, 'original': None, 'scenes': [], 'moods': [], 'places': [],
                     'source': {'workbook': SOURCE_NAME, 'sheet': '词句', 'row': 3}, 'license': None,
                     'rights': {'text': 'unverified', 'translation': 'unverified', 'note': 'unverified', 'original': 'unverified'}}
                ],
                'moods': [
                    {'id': 'calm', 'name': '平静', 'source': {'workbook': SOURCE_NAME, 'sheet': '心情', 'row': 1}},
                    {'id': 'quiet', 'name': '安静', 'source': {'workbook': SOURCE_NAME, 'sheet': '心情', 'row': 2}}
                ],
                'groups': [], 'scenes': [], 'places': [], 'works': [], 'authorProfiles': []
            }
            audit = apply_dedupe(fixture)
            must(len(fixture['pieces']) == 1 and len(fixture['moods']) == 1, '去重后主条/标签数量错误')
            must(fixture['pieces'][0]['moods'] == ['calm'], '同义心情引用未合并')
            must(len(fixture['pieces'][0].get('variants', [])) == 2, '节选与近似重复变体未保留')
            must(fixture['pieces'][0].get('recommendationEligible') is False, '推荐降权未生效')
            must(audit['removedPieces'] == 2, '去重审计数量不一致')
        finally:
            globals()['DEDUPE_RULES_PATH'] = old_rules

    print('[ciju] --selftest 通过（%d 项：哈希、归一、frontmatter、权利分流、OOXML、迁移防覆盖、去重审计）' % tried)


def main():
    parser = argparse.ArgumentParser(description='好词好句 Markdown 真源工具')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--migrate', action='store_true', help='Excel 迁移；只新建 Markdown，不覆盖')
    actions.add_argument('--build', action='store_true', help='从 Markdown 构建 JSON/checksums')
    actions.add_argument('--check', action='store_true', help='校验并比对派生产物，不写盘')
    actions.add_argument('--selftest', action='store_true', help='检查器自检')
    parser.add_argument('--source', type=Path, default=DEFAULT_XLSX, help='迁移源 Excel（默认 ciju-site/data/词句数据.xlsx）')
    args = parser.parse_args()
    try:
        if args.selftest:
            selftest()
        elif args.migrate:
            migrate(args.source)
        else:
            build(args.check or not args.build)
    except (CijuError, OSError, zipfile.BadZipFile, ET.ParseError, ValueError, KeyError) as exc:
        print('[ciju] ERROR: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
