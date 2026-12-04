import os
import json
import csv
import re
import datetime
from collections import Counter

corpus = []
print("正在扫描本地文件夹...")

def clean_csv_text(text):
    if not text: return ""
    return re.sub(r'\s+\|\s+', ' | ', text).strip()

for root, dirs, files in os.walk('.'):
    for file in files:
        file_path = os.path.join(root, file)
        source_name = os.path.relpath(file_path, '.')

        if file.endswith('.csv') and 'feh_skills' in file.lower():
            try:
                with open(file_path, 'r', encoding='utf-8-sig') as f:
                    reader = csv.reader(f)
                    headers = next(reader, None)
                    for row in reader:
                        if len(row) >= 3:
                            skill_name = clean_csv_text(row[0])
                            effect_text = clean_csv_text(row[1]).replace(' | ', ' ')
                            sp_text = clean_csv_text(row[2])
                            combined_text = f"【{skill_name}】(SP: {sp_text}) {effect_text}"
                            corpus.append({
                                "source": source_name, 
                                "text": combined_text,
                                "meta": "",  
                                "type": "skill_desc"  
                            })
            except Exception as e:
                print(f"⚠️ 跳过 CSV 文件: {file_path}")

        elif file.endswith('.txt') or file.endswith('.jsonl'):
            if file.lower() == 'feh_skills_converted.jsonl':
                continue
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    for line in f:
                        text = line.strip()
                        if text:
                            if file.endswith('.jsonl'):
                                try:
                                    obj = json.loads(text)
                                    main_text = obj.get('text') or obj.get('utterance')
                                    if not main_text and obj.values():
                                        main_text = str(list(obj.values())[0])
                                    if main_text:
                                        metadata_parts = []
                                        if 'chapter' in obj: metadata_parts.append(f"章节: {obj['chapter']}")
                                        if 'speaker' in obj: metadata_parts.append(f"说话人: {obj['speaker']}")
                                        if obj.get('type') and obj['type'] != 'skill_desc': metadata_parts.append(f"类型: {obj['type']}")
                                        meta_str = " | ".join(metadata_parts) if metadata_parts else ""
                                        item_type = obj.get('type', '')
                                        corpus.append({"source": source_name, "text": main_text, "meta": meta_str, "type": item_type})
                                    else:
                                        clean_text = " | ".join([str(v) for v in obj.values() if v])
                                        corpus.append({"source": source_name, "text": clean_text, "meta": "", "type": ""})
                                except:
                                    corpus.append({"source": source_name, "text": text, "meta": "", "type": ""})
                            else:
                                corpus.append({"source": source_name, "text": text, "meta": "", "type": ""})
            except Exception as e:
                print(f"⚠️ 跳过文本文件: {file_path}")

with open('data.json', 'w', encoding='utf-8') as f:
    json.dump(corpus, f, ensure_ascii=False)

print(f"Build complete: {len(corpus)} entries written to data.json")

# ── Changelog generation ────────────────────────────────────────────
COUNTS_FILE  = 'data_counts.json'
CHANGELOG_FILE = 'changelog.json'

def norm(p):
    return p.replace('\\', '/')

source_counts = Counter(norm(item['source']) for item in corpus)

# 複数ゲームが混在するファイル（手動抓取）は、本文先頭の【ゲーム名：…】でゲーム別にも数える
MIXED_SOURCES = ('web_scraped',)
GAME_RE = re.compile(r'^【([^】：]+)')
game_counts = {}
for item in corpus:
    src = norm(item['source'])
    if any(k in src for k in MIXED_SOURCES):
        m = GAME_RE.match(item.get('text') or '')
        game = m.group(1).strip() if m else '其他'
        game_counts.setdefault(src, Counter())[game] += 1

prev_counts = {}
try:
    with open(COUNTS_FILE, 'r', encoding='utf-8') as f:
        prev_counts = json.load(f)
except Exception:
    pass
prev_games = prev_counts.pop('_games', {}) or {}

def diff_games(src):
    curr_g, prev_g = game_counts.get(src, {}), prev_games.get(src)
    if prev_g is None:  # 旧スナップショットにゲーム別の数がない
        return None
    out = []
    for g in sorted(set(curr_g) | set(prev_g)):
        c, p = curr_g.get(g, 0), prev_g.get(g, 0)
        if c != p:
            out.append({'name': g, 'prev': p, 'curr': c, 'delta': c - p})
    return out

changes = []
for src in sorted(set(list(source_counts.keys()) + list(prev_counts.keys()))):
    curr = source_counts.get(src, 0)
    prev = prev_counts.get(src, 0)
    if curr != prev:
        ch = {'source': src, 'prev': prev, 'curr': curr, 'delta': curr - prev}
        games = diff_games(src) if src in game_counts or src in prev_games else None
        if games:
            ch['games'] = games
        changes.append(ch)

def merge_same_day(old, new):
    """同じ日の2回目以降の更新は上書きせず、その日最初の prev を保ったまま合算する"""
    by_src = {c['source']: dict(c) for c in old.get('changes', [])}
    for c in new['changes']:
        o = by_src.get(c['source'])
        if not o:
            by_src[c['source']] = c
            continue
        o['curr'] = c['curr']
        o['delta'] = o['curr'] - o['prev']
        g_old = {g['name']: dict(g) for g in o.get('games', [])}
        for g in c.get('games', []):
            if g['name'] in g_old:
                g_old[g['name']]['curr'] = g['curr']
                g_old[g['name']]['delta'] = g['curr'] - g_old[g['name']]['prev']
            else:
                g_old[g['name']] = g
        games = [g for g in g_old.values() if g['delta'] != 0]
        if games:
            o['games'] = sorted(games, key=lambda g: g['name'])
        else:
            o.pop('games', None)
    merged = [c for c in by_src.values() if c['delta'] != 0]
    return {'date': new['date'], 'total': new['total'], 'changes': sorted(merged, key=lambda c: c['source'])}

if changes and prev_counts:
    today = datetime.date.today().isoformat()
    entry = {'date': today, 'total': len(corpus), 'changes': changes}
    log = []
    try:
        with open(CHANGELOG_FILE, 'r', encoding='utf-8') as f:
            log = json.load(f)
    except Exception:
        pass
    if log and log[0].get('date') == today:
        log[0] = merge_same_day(log[0], entry)
    else:
        log.insert(0, entry)
    log = log[:12]
    with open(CHANGELOG_FILE, 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=2)
    print(f"Changelog updated: {len(changes)} source(s) changed")

snapshot = dict(source_counts)
snapshot['_games'] = {src: dict(c) for src, c in game_counts.items()}
with open(COUNTS_FILE, 'w', encoding='utf-8') as f:
    json.dump(snapshot, f, ensure_ascii=False, indent=2)
print(f"Counts snapshot saved")