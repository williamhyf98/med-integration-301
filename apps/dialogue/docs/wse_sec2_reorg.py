# -*- coding: utf-8 -*-
"""自动化重排「二、阶段流程处置」：把 MARCH/START 各分项归整到「按X方式进行处理」下的 (a)(b)(c)… 子项。
- MARCH：（a）**大出血**（**M**assive hemorrhage）：xxx  （中文加粗 + 英文首字母加粗）
- START：（a）**行走能力**：xxx                          （无英文全称，仅加粗中文）
- 非 MARCH/START（手术组/收容处置组等流程步骤）：二段保持原样。
只改写第二段，其余段落原样保留。
"""
import json, re
from collections import Counter

SRC = '/ultrafast_share/home/chenchi/wound_stage_eval_train_sft_promptlite_ct4/train_sft_clean_intranet.jsonl'
OUT = '/tmp/train_sft_sec2_reorg.jsonl'

SUBS = 'abcdefgh'
# 各框架的分项顺序（用英文首词/关键词匹配；中文名与英文全称从原文提取，不硬编码）
FW_ORDER = {
    'MARCH': ['Massive', 'Airway', 'Respiration', 'Circulation', r'Hypothermia|Head'],
    'ABCDE': ['Airway', 'Breathing', 'Circulation', 'Disability', 'Exposure'],
}

def a_of(r): return next(m['content'] for m in r['messages'] if m['role'] == 'assistant')
def u_of(r): return next(m['content'] for m in r['messages'] if m['role'] == 'user')

def split_colon(s):
    m = re.split(r'[：:]', s, 1)
    return (m[0], m[1].strip()) if len(m) == 2 else (s, '')

def strip_num(s):
    return re.sub(r'^\s*\d+[\.、]\s*', '', s).strip()

def split_sections(t):
    """返回 [(no, headline, body_lines_str)] 保序，用于原样重组其它段。"""
    parts = re.split(r'(?m)^([一二三四五六七八]、[^\n]*)$', t)
    # parts: [pre, head1, body1, head2, body2, ...]
    secs = []
    i = 1
    while i < len(parts):
        head = parts[i]; body = parts[i+1] if i+1 < len(parts) else ''
        secs.append([head, body])
        i += 2
    return parts[0], secs

def parse_item(ln):
    """把一行拆为 START分项 / 英文中文分项(MARCH/ABCDE) / 普通行。"""
    rest = strip_num(ln)
    head, content = split_colon(rest)
    h = head.strip()
    if h.startswith('START'):
        return {'type': 'start', 'name': re.sub(r'^START\s*', '', h).strip(), 'content': content, 'raw': rest}
    m = re.match(r'^([A-Za-z][A-Za-z /]*?)\s+([\u4e00-\u9fff/、·]+)\s*$', h)
    if m:
        return {'type': 'enzh', 'en': m.group(1).strip(), 'zh': m.group(2).strip(), 'content': content, 'raw': rest}
    return {'type': 'plain', 'content': content, 'raw': rest}

def detect_fw(items):
    allen = ' '.join(it['en'] for it in items if it['type'] == 'enzh')
    if re.search('Massive|Respiration|Hypothermia', allen): return 'MARCH'
    if re.search('Breathing|Disability|Exposure', allen): return 'ABCDE'
    if any(it['type'] == 'start' for it in items): return 'START'
    return None

def reorg(lines):
    items = [parse_item(l) for l in lines]
    fw = detect_fw(items)
    if fw is None:
        return None
    out = []; idx = 1
    if fw == 'START':
        starts = [it for it in items if it['type'] == 'start']
        if len(starts) < 2: return None
        inserted = False
        for it in items:
            if it['type'] == 'start':
                if not inserted:
                    out.append(f'{idx}. 按START方式进行处理')
                    for si, s in enumerate(starts):
                        out.append(f'\t（{SUBS[si]}）**{s["name"]}**：{s["content"]}')
                    idx += 1; inserted = True
            else:
                out.append(f'{idx}. {it["raw"]}'); idx += 1
        return '\n'.join(out)
    # MARCH / ABCDE
    order = FW_ORDER[fw]
    def match_order(it):
        if it['type'] != 'enzh': return None
        for oi, pat in enumerate(order):
            if re.search(pat, it['en']): return oi
        return None
    fw_items = sorted([(match_order(it), it) for it in items if match_order(it) is not None], key=lambda x: x[0])
    if len(fw_items) < 2:
        return None
    inserted = False
    for it in items:
        if match_order(it) is not None:
            if not inserted:
                out.append(f'{idx}. 按{fw}方式进行处理')
                for si, (_, fi) in enumerate(fw_items):
                    en, zh = fi['en'], fi['zh']
                    out.append(f'\t（{SUBS[si]}）**{zh}**（**{en[0]}**{en[1:]}）：{fi["content"]}')
                idx += 1; inserted = True
        else:
            out.append(f'{idx}. {it["raw"]}'); idx += 1
    return '\n'.join(out)

def transform(assistant):
    pre, secs = split_sections(assistant)
    kind = 'other'
    for s in secs:
        if s[0].startswith('二、'):
            body = s[1].strip('\n')
            lines = [l for l in body.split('\n') if l.strip()]
            items = [parse_item(l) for l in lines]
            fw = detect_fw(items)
            new = reorg(lines)
            if new is not None:
                kind = fw
                s[1] = '\n' + new + '\n'
            break
    rebuilt = pre + '\n'.join(h + b for h, b in secs) if False else None
    # 重新拼接：pre + 各段(head+body)
    out = pre
    for h, b in secs:
        out += h + b
    return out, kind

if __name__ == '__main__':
    rows = [json.loads(l) for l in open(SRC, encoding='utf-8') if l.strip()]
    kinds = Counter(); samples = {}
    new_rows = []
    for r in rows:
        old_a = a_of(r)
        new_a, kind = transform(old_a)
        kinds[kind] += 1
        # 保存样例（MARCH / START 各一条）
        if kind in ('MARCH', 'START') and kind not in samples:
            samples[kind] = (old_a, new_a)
        nr = json.loads(json.dumps(r))
        for m in nr['messages']:
            if m['role'] == 'assistant':
                m['content'] = new_a
        new_rows.append(nr)
    with open(OUT, 'w', encoding='utf-8') as f:
        for nr in new_rows:
            f.write(json.dumps(nr, ensure_ascii=False) + '\n')
    print('转换统计:', dict(kinds), ' 输出:', OUT)
    for k in ('MARCH', 'START'):
        if k in samples:
            old, new = samples[k]
            def sec2(t):
                m = re.search(r'二、[^\n]*\n(.*?)(?=\n[一三四五六七八]、|\Z)', t, re.S); return m.group(1).strip() if m else ''
            print(f'\n================= {k} · 转换前 二段 =================')
            print(sec2(old))
            print(f'================= {k} · 转换后 二段 =================')
            print(sec2(new))
