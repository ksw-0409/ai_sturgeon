"""AI 챗 평가: 실제 Claude가 사람의 말을 ai_prompt.md대로 파라미터로 바꾸는지 채점한다.

평가 세트(chat_eval/cases.json)의 요청을 편집기와 같은 모양의 상태와 함께 ai.ask()로 보내고,
돌아온 값이 기대한 값(정확한 값, 허용 범위, 방향, 바꾸면 안 되는 값)과 맞는지 항목별로 센다.
화면과 같은 경로(ai.ask → ai.parse → ai.clean)를 쓰고, 검사 전의 날 답도 따로 보관한다.

    .venv\\Scripts\\python chat_eval/eval_chat.py --dry-run              # 부르지 않고 몇 번 부를지와 요청 크기만 본다
    .venv\\Scripts\\python chat_eval/eval_chat.py --show lock-07          # 한 요청에 보낼 상태와 말을 그대로 보여 준다
    .venv\\Scripts\\python chat_eval/eval_chat.py                         # 모든 요청을 한 번씩 (API 비용이 든다)
    .venv\\Scripts\\python chat_eval/eval_chat.py --repeat 5 --only 난이도  # 같은 요청을 5번씩 보내 흔들림을 본다
    .venv\\Scripts\\python chat_eval/eval_chat.py --rescore chat_eval/results/20261218-120000/runs.jsonl   # 저장한 답을 다시 채점

이 폴더에 평가에 필요한 것이 모두 있고, 결과는 chat_eval/results/<시각>/에 report.md(보고서용 표), cases.csv(요청별), runs.jsonl(날 답)로 남는다.
"""
import argparse
import collections
import csv
import datetime
import hashlib
import json
import math
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import ai  # noqa: E402  편집기와 같은 ai.py를 쓴다

CASES_FILE = os.path.join(HERE, 'cases.json')
MAPS_FILE = os.path.join(HERE, 'maps.json')
OUT_DIR = os.path.join(HERE, 'results')
PROMPTS_DIR = os.path.join(HERE, 'prompts')     # 보정한 지침의 버전별 사본. 결과가 어느 지침으로 나왔는지 찾는 데 쓴다

# 화면(web/index.html)의 params()와 같은 이름과 순서, 처음 값
DEFAULT_PARAMS = {'cols': 64, 'safeStart': 5, 'keepHeight': True, 'section': None, 'locks': [],
                  'item': None, 'gap': None, 'brick': None, 'pipe': None, 'block': None, 'enemy': None,
                  'platformMin': 0, 'platformMax': 0, 'platformGap': 0, 'platformGapMax': 0, 'maxStep': 0}
TILE_NAMES = {'item': '아이템', 'gap': '구멍', 'brick': '벽돌', 'pipe': '파이프', 'block': '쌓인 땅', 'enemy': '적'}
ALL_TILES = list(TILE_NAMES.values())
SYMBOLS = '- 빈칸, X 땅, S 벽돌, Q 아이템, <>[] 파이프, E 적, { 시작, } 끝'

EXPECT_KEYS = {'make', 'keep', 'set', 'only', 'no_change', 'difficulty', 'moved', 'feasible', 'pit', 'some_down', 'reply_not', 'raw_ok'}
# 보고서에 쓰는 검사 이름
CHECK_NAMES = {'json': 'JSON 형식', 'make': '맵 만들기 판단(make)', 'keep': '유지 판단(keep)', 'exact': '정확한 값',
               'range': '허용 범위', 'dir': '바뀐 방향', 'absent': '건드리면 안 되는 값', 'only': '요청하지 않은 값 안 바꿈',
               'no_change': '값을 바꾸지 않음', 'difficulty': '난이도 다섯 기준의 방향', 'moved': '움직인 기준 수',
               'feasible': '만들 수 있는 한계(구멍+적)', 'pit': '구역의 큰 구덩이', 'some_down': '실패 후 조건 완화', 'reply_not': '답에 넣으면 안 되는 말',
               'raw_ok': '검사기 손질 없이 올바른 값'}


# ---------------------------------------------------------------- 상태 만들기

def count_tiles(tiles, section=None):
    """화면의 CONTROLS[].count와 같은 방법으로 센다. section이 있으면 그 안만."""
    rows, cols = len(tiles), len(tiles[0])
    if section:
        c0, c1 = section[0] - 1, section[1]
        r0, r1 = (section[2] - 1, section[3]) if len(section) == 4 else (0, rows)
        tiles = [''.join(t if r0 <= r < r1 and c0 <= c < c1 else ' ' for c, t in enumerate(row)) for r, row in enumerate(tiles)]
    count = lambda rows_, text: ''.join(rows_).count(text)
    block = sum(count([row[:-4] if r == rows - 2 else row], 'X') for r, row in enumerate(tiles[:-1]))
    return {'아이템': count(tiles, 'Q') + count(tiles, '?'), '구멍': tiles[-1].count('-'), '벽돌': count(tiles, 'S'),
            '파이프': count(tiles, '<'), '쌓인 땅': block, '적': count(tiles, 'E')}


def build_state(case, maps):
    """편집기가 /api/chat에 보내는 것과 같은 (상태, 대화)."""
    given = case.get('state', {})
    params = dict(DEFAULT_PARAMS)
    tiles = None
    if given.get('map'):
        fixture = maps[given['map']]
        params.update(fixture['params'])
        tiles = fixture['tiles']
    if given.get('params', {}).get('section'):
        # 화면은 구역을 고르면 타일 수를 자동으로, 플랫폼 조건(높이 차 빼고)을 끔으로 돌린다(setPick)
        params.update({name: None for name in TILE_NAMES})
        params.update(platformMin=0, platformMax=0, platformGap=0, platformGapMax=0)
    params.update(given.get('params', {}))
    state = {'파라미터': params, '마지막_실패': given.get('fail'),
             '쓸_수_있는_타일': given.get('tiles', ALL_TILES),
             '적이_공중에도_나옴': given.get('air_enemy', True)}
    if tiles:
        state['지금_타일_수'] = count_tiles(tiles, params['section'])
        state['지금_맵'] = {'가로': len(tiles[0]), '세로': len(tiles), '기호': SYMBOLS, '타일': tiles}
    history = [{'role': role, 'text': text} for role, text in case.get('history', [])]
    return state, history


# ---------------------------------------------------------------- 채점

def raw_answer(text):
    """(엄격한 JSON인지, 답에서 꺼낸 dict 또는 None). 엄격함은 지침대로 JSON 하나만 냈는지다."""
    try:
        strict = json.loads(text.strip())
    except ValueError:
        strict = None
    data = None
    start, end = text.find('{'), text.rfind('}')
    if start >= 0:
        try:
            data = json.loads(text[start:end + 1])
        except ValueError:
            data = None
    is_strict = isinstance(strict, dict) and {'reply', 'set', 'make', 'keep'} <= set(strict)
    return is_strict, data if isinstance(data, dict) else None


def effective(name, params, counts):
    """파라미터의 실제 값. 자동(null)이면 지금 맵의 타일 수. 모르면 None."""
    value = params.get(name)
    if value is None and name in TILE_NAMES and counts:
        return counts.get(TILE_NAMES[name])
    return value


def norm(name, value):
    """비교를 위한 정리. locks는 순서를 무시한다."""
    if name == 'locks' and isinstance(value, list):
        return sorted(json.dumps(one) for one in value)
    return value


def size_rank(name, value):
    """플랫폼 값을 '클수록 어려운/쉬운' 비교가 되게 바꾼다. 0(끔)의 뜻이 이름마다 다르다."""
    if value is None:
        return None
    if name in ('platformMax', 'platformGapMax'):
        return float('inf') if value == 0 else value     # 최대 0은 제한 없음
    return max(value, 1)                                   # 최소 0과 1은 제한 없음


# 어렵게 할 때 각 값이 움직일 방향. +1 커짐, -1 작아짐
HARDER = {'item': -1, 'enemy': +1, 'gap': +1, 'platformMin': -1, 'platformMax': -1, 'platformGap': +1, 'platformGapMax': +1}
CRITERIA = {'아이템': ('item',), '적': ('enemy',), '구멍': ('gap',), '발판 크기': ('platformMin', 'platformMax'),
            '발판 간격': ('platformGap', 'platformGapMax')}


def score(case, state, answer, raw_text):
    """[(검사 이름, 통과, 설명)]. answer는 ai.parse()의 결과."""
    expect = case['expect']
    before = state['파라미터']
    counts = state.get('지금_타일_수')
    changes = answer['set']
    after = {**before, **changes}
    checks = []

    def add(kind, ok, detail=''):
        checks.append((kind, bool(ok), detail))

    is_strict, raw = raw_answer(raw_text)
    add('json', is_strict, '' if is_strict else '설명이나 코드 블록이 붙었거나 JSON이 아님')
    if 'make' in expect:
        add('make', answer['make'] == expect['make'], 'make=%s' % answer['make'])
    if 'keep' in expect:
        add('keep', answer['keep'] == expect['keep'], 'keep=%s' % answer['keep'])

    for name, rule in expect.get('set', {}).items():
        got = after.get(name)
        in_set = name in changes
        if isinstance(rule, dict) and rule.get('if_make') and not answer['make']:
            continue
        if isinstance(rule, dict) and rule.get('or_absent') and not in_set:
            add('range' if 'range' in rule else 'exact', True)
            continue
        if isinstance(rule, dict) and 'absent' in rule:
            ok = not in_set or norm(name, changes[name]) == norm(name, before.get(name))
            add('absent', ok, '%s를 %s로 바꿈' % (name, json.dumps(changes.get(name), ensure_ascii=False)))
        elif isinstance(rule, dict) and 'range' in rule:
            low, high = rule['range']
            if rule.get('per32') and isinstance(after.get('cols'), int):
                # 지침의 "32열 기준, 길이에 비례" 값: 적용한 뒤의 길이에 맞춰 범위를 늘리거나 줄인다
                low, high = math.floor(low * after['cols'] / 32), math.ceil(high * after['cols'] / 32)
            value = effective(name, after, counts) if rule.get('auto_count') else got
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high
            add('range', ok, '%s=%s (기대 %s~%s)' % (name, json.dumps(value), low, high))
        elif isinstance(rule, dict) and 'any_of' in rule:
            ok = any(norm(name, got) == norm(name, one) for one in rule['any_of'])
            add('exact', ok, '%s=%s (기대 %s 중 하나)' % (name, json.dumps(got, ensure_ascii=False), json.dumps(rule['any_of'], ensure_ascii=False)))
        elif isinstance(rule, dict) and 'dir' in rule:
            old, new = effective(name, before, counts), effective(name, after, counts)
            if old is None or new is None:
                add('dir', False, '%s의 전후 값을 알 수 없음' % name)
            else:
                want = rule['dir']
                ok = {'up': new > old, 'down': new < old, 'same': new == old}[want]
                add('dir', ok, '%s: %s → %s (기대 %s)' % (name, old, new, {'up': '증가', 'down': '감소', 'same': '그대로'}[want]))
        else:
            ok = norm(name, got) == norm(name, rule)
            add('exact', ok, '%s=%s (기대 %s)' % (name, json.dumps(got, ensure_ascii=False), json.dumps(rule, ensure_ascii=False)))

    really_changed = [name for name in changes if norm(name, changes[name]) != norm(name, before.get(name))]
    if 'only' in expect:
        extra = [name for name in really_changed if name not in expect['only']]
        add('only', not extra, '요청하지 않은 값: %s' % ', '.join(extra))
    if expect.get('no_change'):
        add('no_change', not really_changed, '바꾼 값: %s' % ', '.join(really_changed))

    if 'difficulty' in expect:
        sign = +1 if expect['difficulty'] == 'harder' else -1
        wrong, moved = [], set()
        for label, names in CRITERIA.items():
            for name in names:
                old, new = size_rank(name, effective(name, before, counts)), size_rank(name, effective(name, after, counts))
                if old is None or new is None or old == new:
                    continue
                moved.add(label)
                if (new - old) * HARDER[name] * sign < 0:
                    wrong.append('%s %s→%s' % (name, effective(name, before, counts), effective(name, after, counts)))
        add('difficulty', not wrong, '반대로 움직임: ' + ', '.join(wrong))
        if 'moved' in expect:
            low, high = expect['moved']
            add('moved', low <= len(moved) <= high, '움직인 기준 %d개 %s (기대 %d~%d)' % (len(moved), sorted(moved), low, high))

    if expect.get('feasible') and answer['make'] and not after.get('section'):
        gap, enemy = effective('gap', after, counts), effective('enemy', after, counts)
        limit = after['cols'] * (18 / 32 if state['적이_공중에도_나옴'] else 0.5)
        if gap is not None and enemy is not None:
            add('feasible', gap + enemy <= limit, 'gap+enemy=%s, 한계 %.1f (cols %s)' % (gap + enemy, limit, after['cols']))
    if 'pit' in expect:     # 구역에 큰 구덩이 하나: 바닥 두 행으로 좁힌 구역의 너비 = gap, 6칸 이하
        low, high = expect['pit']
        rows = state['지금_맵']['세로']
        area, gap = after.get('section'), after.get('gap')
        ok = (isinstance(area, list) and len(area) == 4 and area[2:] == [rows - 1, rows] and low <= area[0] <= area[1] <= high
              and gap == area[1] - area[0] + 1 <= 6)
        add('pit', ok, 'section=%s, gap=%s (기대: %d~%d열 안, 바닥 두 행, gap=너비≤6)' % (area, gap, low, high))
    if 'some_down' in expect:
        down = [name for name in expect['some_down']
                if (effective(name, after, counts) or 0) < (effective(name, before, counts) or 0)]
        add('some_down', bool(down), '줄인 값 없음' if not down else '')
    for text in expect.get('reply_not', []):
        add('reply_not', text not in answer['reply'], '답에 "%s"가 들어 있음' % text)
    if expect.get('raw_ok'):
        fixed = fixed_by_clean(raw)
        add('raw_ok', not fixed, '검사기가 고친 값: ' + ', '.join(fixed))
    return checks


def fixed_by_clean(raw):
    """AI가 낸 set 중 clean()이 버리거나 범위 안으로 고친 이름."""
    given = raw.get('set') if isinstance(raw, dict) else None
    if not isinstance(given, dict):
        return []
    cleaned = ai.clean(given)
    return [name for name, value in given.items()
            if name not in cleaned or (cleaned[name] != value and not (name.startswith('platform') and value == 1))]


# ---------------------------------------------------------------- 부르기

local = threading.local()     # 스레드마다 이번 호출의 보낸 글과 날 답


def call(message, state, history, show_only=False):
    """ai.ask()를 그대로 쓰고 (검사한 결과, 검사 전의 날 답, 걸린 초, 보낸 글)을 돌려준다.
    show_only면 AI를 부르지 않고 보낼 글만 얻는다."""
    local.seen, local.show_only = {}, show_only
    start = time.time()
    answer = ai.ask(message, state, history)
    return answer, local.seen.get('raw', ''), time.time() - start, local.seen.get('prompt', '')


def install_hooks(model, backend):
    """ai.py를 고치지 않고 날 답을 엿듣는다. --model과 --backend도 여기서 적용한다."""
    real_api, real_code, real_setting = ai._call_api, ai._call_claude_code, ai.setting

    def hook(real):
        def inner(*args):
            local.seen['prompt'] = args[-1]
            if local.show_only:
                return '{}'
            local.seen['raw'] = real(*args)
            return local.seen['raw']
        return inner

    def setting(name, default=None):
        if name == 'MAP_AI_MODEL' and model:
            return model
        if name == 'ANTHROPIC_API_KEY' and backend == 'cli':
            return None
        return real_setting(name, default)

    ai._call_api, ai._call_claude_code, ai.setting = hook(real_api), hook(real_code), setting


# ---------------------------------------------------------------- 집계와 보고서

def summarize(runs, cases):
    by_id = {case['id']: case for case in cases}
    done = [run for run in runs if 'error' not in run]
    lines = []
    total_pass = sum(run['pass'] for run in done)
    times = [run['seconds'] for run in done]
    strict = sum(run['json_strict'] for run in done)
    fixed = sum(bool(run['fixed']) for run in done)
    lines.append('## 전체')
    lines.append('')
    lines.append('| 항목 | 값 |')
    lines.append('|---|---|')
    lines.append('| 요청 수 × 반복 | %d × %d = %d번 |' % (len({r['id'] for r in runs}), max(r['round'] for r in runs) if runs else 0, len(runs)))
    lines.append('| 호출 실패(채점에서 뺌) | %d번 |' % (len(runs) - len(done)))
    if done:
        lines.append('| **모든 검사를 통과한 답** | **%s** |' % pct(total_pass, len(done)))
        lines.append('| 지침대로 JSON만 낸 답 | %s |' % pct(strict, len(done)))
        lines.append('| 검사기(clean)가 값을 버리거나 고친 답 | %s |' % pct(fixed, len(done)))
        lines.append('| 응답 시간 중앙값 / 최대 | %.1f초 / %.1f초 |' % (statistics.median(times), max(times)))
    lines.append('')

    lines.append('## 범주별')
    lines.append('')
    lines.append('통과는 그 답이 기대한 검사를 모두 통과했다는 뜻이다. JSON 형식은 편집기가 코드 블록 안의 JSON도 꺼내 쓰므로 통과 여부에 넣지 않고 따로 센다.')
    lines.append('')
    lines.append('| 범주 | 답 수 | 통과 | make 정확 | keep 정확 | 값 검사 통과 |')
    lines.append('|---|---|---|---|---|---|')
    groups = collections.OrderedDict()
    for case in cases:
        groups.setdefault(case['category'], [])
    for run in done:
        groups[by_id[run['id']]['category']].append(run)
    for name, group in groups.items():
        if not group:
            continue
        lines.append('| %s | %d | %s | %s | %s | %s |' % (
            name, len(group), pct(sum(r['pass'] for r in group), len(group)),
            check_rate(group, ('make',)), check_rate(group, ('keep',)),
            check_rate(group, ('exact', 'range', 'dir', 'absent', 'only', 'no_change', 'difficulty', 'moved', 'feasible', 'pit', 'some_down'))))
    lines.append('')

    lines.append('## 검사 항목별')
    lines.append('')
    lines.append('| 검사 | 통과 / 검사 수 | 비율 |')
    lines.append('|---|---|---|')
    tally = collections.OrderedDict((kind, [0, 0]) for kind in CHECK_NAMES)
    for run in done:
        for kind, ok, _ in run['checks']:
            tally[kind][0] += ok
            tally[kind][1] += 1
    for kind, (good, all_) in tally.items():
        if all_:
            lines.append('| %s | %d / %d | %.0f%% |' % (CHECK_NAMES[kind], good, all_, 100 * good / all_))
    lines.append('')

    rounds = collections.defaultdict(list)
    for run in done:
        rounds[run['id']].append(run)
    repeated = {key: group for key, group in rounds.items() if len(group) > 1}
    if repeated:
        same = sum(len({json.dumps([r['answer']['set'], r['answer']['make'], r['answer']['keep']], sort_keys=True) for r in group}) == 1
                   for group in repeated.values())
        always = sum(all(r['pass'] for r in group) for group in repeated.values())
        never = sum(not any(r['pass'] for r in group) for group in repeated.values())
        lines.append('## 반복성 (같은 요청을 여러 번)')
        lines.append('')
        lines.append('| 항목 | 값 |')
        lines.append('|---|---|')
        lines.append('| 매번 똑같은 값을 낸 요청 | %s |' % pct(same, len(repeated)))
        lines.append('| 매번 통과한 요청 | %s |' % pct(always, len(repeated)))
        lines.append('| 한 번도 통과하지 못한 요청 | %s |' % pct(never, len(repeated)))
        lines.append('| 통과와 실패가 섞인 요청 | %s |' % pct(len(repeated) - always - never, len(repeated)))
        lines.append('')

    failed = [run for run in done if not run['pass']]
    if failed:
        lines.append('## 통과하지 못한 답')
        lines.append('')
        lines.append('| 요청 | 말 | 틀린 검사 | AI가 바꾼 값 (make, keep) |')
        lines.append('|---|---|---|---|')
        for run in failed:
            case = by_id[run['id']]
            wrong = '; '.join('%s: %s' % (CHECK_NAMES[kind], detail) for kind, ok, detail in run['checks'] if not ok)
            lines.append('| %s #%d | %s | %s | `%s` (%s, %s) |' % (
                run['id'], run['round'], cell(case['message']), cell(wrong),
                cell(json.dumps(run['answer']['set'], ensure_ascii=False)), run['answer']['make'], run['answer']['keep']))
        lines.append('')
    errors = [run for run in runs if 'error' in run]
    if errors:
        lines.append('## 호출 실패')
        lines.append('')
        for run in errors:
            lines.append('- %s #%d: %s' % (run['id'], run['round'], cell(run['error'])))
        lines.append('')
    return '\n'.join(lines)


def pct(good, total):
    return '%d / %d (%.0f%%)' % (good, total, 100 * good / total) if total else '-'


def check_rate(group, kinds):
    good = total = 0
    for run in group:
        for kind, ok, _ in run['checks']:
            if kind in kinds:
                good += ok
                total += 1
    return '%.0f%%' % (100 * good / total) if total else '-'


def cell(text):
    return str(text).replace('|', '\\|').replace('\n', ' ')


def prompt_version():
    """지금 ai_prompt.md와 내용이 같은 prompts/의 사본 이름. 없으면 해시만."""
    with open(ai.PROMPT_FILE, 'rb') as f:
        data = f.read()
    digest = hashlib.sha256(data).hexdigest()[:8]
    for name in sorted(os.listdir(PROMPTS_DIR)) if os.path.isdir(PROMPTS_DIR) else []:
        with open(os.path.join(PROMPTS_DIR, name), 'rb') as f:
            if f.read() == data:
                return '%s (%s)' % (os.path.splitext(name)[0], digest)
    return '사본 없음 (%s). chat_eval/prompts/에 버전 이름으로 복사해 두세요' % digest


def load_runs(path):
    """runs.jsonl 또는 그것이 든 결과 폴더."""
    if os.path.isdir(path):
        path = os.path.join(path, 'runs.jsonl')
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f]


def compare(before_path, after_path, cases, maps):
    """두 실행을 지금의 평가 세트로 다시 채점해 범주별 통과율과 좋아진/나빠진 요청을 보여 준다."""
    by_id = {case['id']: case for case in cases}

    def graded(path):
        runs = [run if 'error' in run else {**run, **grade(by_id[run['id']], maps, run['raw'], run['seconds'], run['round'])}
                for run in load_runs(path) if run['id'] in by_id]
        rate = collections.defaultdict(list)
        for run in runs:
            if 'error' not in run:
                rate[run['id']].append(run['pass'])
        return runs, {key: sum(values) / len(values) for key, values in rate.items()}

    before, before_rate = graded(before_path)
    after, after_rate = graded(after_path)
    both = [case for case in cases if case['id'] in before_rate and case['id'] in after_rate]
    lines = ['## 범주별 통과율', '', '| 범주 | 요청 수 | 전 | 후 | 차이 |', '|---|---|---|---|---|']
    groups = collections.OrderedDict()
    for case in both:
        groups.setdefault(case['category'], []).append(case['id'])
    rows = list(groups.items()) + [('**전체**', [case['id'] for case in both])]
    for name, ids in rows:
        old = 100 * sum(before_rate[key] for key in ids) / len(ids)
        new = 100 * sum(after_rate[key] for key in ids) / len(ids)
        lines.append('| %s | %d | %.0f%% | %.0f%% | %+.0f%%p |' % (name, len(ids), old, new, new - old))
    lines.append('')
    for title, pick in (('좋아진 요청', lambda a, b: b > a), ('나빠진 요청', lambda a, b: b < a)):
        changed = [case for case in both if pick(before_rate[case['id']], after_rate[case['id']])]
        lines += ['## %s (%d개)' % (title, len(changed)), '']
        if changed:
            lines += ['| 요청 | 말 | 전 | 후 |', '|---|---|---|---|']
            lines += ['| %s | %s | %.0f%% | %.0f%% |' % (case['id'], cell(case['message']), 100 * before_rate[case['id']], 100 * after_rate[case['id']])
                      for case in changed]
        lines.append('')
    lines.append('통과율은 요청마다 반복한 답 중 통과한 비율의 평균이다. 두 실행 모두 지금의 cases.json으로 다시 채점했다.')
    return '\n'.join(lines)


def write_outputs(folder, runs, cases, meta):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    with open(os.path.join(folder, 'runs.jsonl'), 'w', encoding='utf-8') as f:
        for run in runs:
            f.write(json.dumps(run, ensure_ascii=False) + '\n')
    by_id = {case['id']: case for case in cases}
    with open(os.path.join(folder, 'cases.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        out = csv.writer(f)
        out.writerow(['id', '범주', '말', '반복', '통과', '틀린 검사', 'set', 'make', 'keep', '답', '초'])
        for run in runs:
            case = by_id[run['id']]
            if 'error' in run:
                out.writerow([run['id'], case['category'], case['message'], run['round'], '호출 실패', run['error'], '', '', '', '', ''])
                continue
            wrong = '; '.join('%s: %s' % (CHECK_NAMES[kind], detail) for kind, ok, detail in run['checks'] if not ok)
            out.writerow([run['id'], case['category'], case['message'], run['round'], 'O' if run['pass'] else 'X', wrong,
                          json.dumps(run['answer']['set'], ensure_ascii=False), run['answer']['make'], run['answer']['keep'],
                          run['answer']['reply'], '%.1f' % run['seconds']])
    report = '# AI 챗 평가 결과\n\n' + '\n'.join('- %s: %s' % pair for pair in meta.items()) + '\n\n' + summarize(runs, cases)
    with open(os.path.join(folder, 'report.md'), 'w', encoding='utf-8') as f:
        f.write(report)
    return report


# ---------------------------------------------------------------- 실행

def load_cases(only=None, ids=None):
    with open(CASES_FILE, encoding='utf-8') as f:
        cases = json.load(f)['cases']
    with open(MAPS_FILE, encoding='utf-8') as f:
        maps = json.load(f)
    seen = set()
    for case in cases:     # 기대값의 오타는 조용히 채점에서 빠지므로 먼저 막는다
        if case['id'] in seen:
            raise SystemExit('요청 id가 겹칩니다: ' + case['id'])
        seen.add(case['id'])
        wrong = set(case['expect']) - EXPECT_KEYS
        wrong |= {name for name in case['expect'].get('set', {}) if name not in DEFAULT_PARAMS}
        wrong |= {name for name in case['expect'].get('only', []) if name not in DEFAULT_PARAMS}
        if case.get('state', {}).get('map') and case['state']['map'] not in maps:
            wrong.add(case['state']['map'])
        if wrong:
            raise SystemExit('%s: 모르는 이름 %s' % (case['id'], ', '.join(sorted(wrong))))
    if only:
        cases = [case for case in cases if case['category'] in only]
    if ids:
        cases = [case for case in cases if case['id'] in ids]
    return cases, maps


def rescore(path, cases, maps):
    """저장한 날 답을 지금의 평가 세트로 다시 채점한다. 기대값을 고쳐도 다시 부르지 않아도 된다."""
    by_id = {case['id']: case for case in cases}
    runs = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            run = json.loads(line)
            if run['id'] not in by_id:
                continue
            if 'error' not in run:
                run.update(grade(by_id[run['id']], maps, run['raw'], run['seconds'], run['round']))
            runs.append(run)
    return runs


def grade(case, maps, raw_text, seconds, round_):
    state, _ = build_state(case, maps)
    answer = ai.parse(raw_text)
    checks = score(case, state, answer, raw_text)
    is_strict, raw = raw_answer(raw_text)
    return {'id': case['id'], 'round': round_, 'seconds': round(seconds, 2), 'raw': raw_text, 'answer': answer,
            'json_strict': is_strict, 'fixed': fixed_by_clean(raw), 'checks': checks,
            # 코드 블록이 붙어도 편집기는 JSON을 꺼내 쓰므로, 형식은 따로 집계하고 통과 여부에는 넣지 않는다
            'pass': all(ok for kind, ok, _ in checks if kind != 'json')}


def main():
    parser = argparse.ArgumentParser(description='AI 챗이 말을 지침대로 파라미터로 바꾸는지 채점한다.')
    parser.add_argument('--repeat', type=int, default=1, help='같은 요청을 몇 번씩 보낼지 (흔들림 측정)')
    parser.add_argument('--only', nargs='+', help='이 범주만 (예: 난이도 잠근_구간)')
    parser.add_argument('--ids', nargs='+', help='이 요청만')
    parser.add_argument('--model', help='쓸 모델. 없으면 .env의 MAP_AI_MODEL, 그것도 없으면 ai.py의 기본값')
    parser.add_argument('--backend', choices=['auto', 'api', 'cli'], default='auto',
                        help='auto는 편집기와 같다(API 키가 있으면 API). cli는 PC의 Claude Code로만 부른다')
    parser.add_argument('--workers', type=int, default=4, help='동시에 보낼 요청 수')
    parser.add_argument('--dry-run', action='store_true', help='부르지 않고 몇 번 부를지와 요청 크기만 보여 준다')
    parser.add_argument('--show', metavar='ID', help='이 요청에 보낼 상태와 말을 그대로 보여 주고 끝낸다 (부르지 않음)')
    parser.add_argument('--rescore', metavar='runs.jsonl', help='저장한 답을 다시 채점한다 (부르지 않음)')
    parser.add_argument('--compare', nargs=2, metavar=('전', '후'), help='두 실행(결과 폴더나 runs.jsonl)을 비교한다 (부르지 않음)')
    parser.add_argument('--out', help='결과 폴더. 없으면 chat_eval/results/<시각>')
    args = parser.parse_args()
    only = [name.replace('_', ' ') for name in args.only] if args.only else None
    cases, maps = load_cases(only, args.ids)
    if not cases:
        raise SystemExit('고른 요청이 없습니다.')
    folder = args.out or os.path.join(OUT_DIR, datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))

    if args.compare:
        text = '# 보정 전후 비교\n\n- 전: %s\n- 후: %s\n\n' % tuple(args.compare) + compare(*args.compare, cases, maps)
        print(text)
        if args.out:
            os.makedirs(args.out, exist_ok=True)
            with open(os.path.join(args.out, 'compare.md'), 'w', encoding='utf-8') as f:
                f.write(text)
        return

    if args.rescore:
        runs = rescore(args.rescore, cases, maps)
        print(write_outputs(folder, runs, cases, {'다시 채점한 답': args.rescore}))
        print('\n저장:', folder)
        return

    install_hooks(args.model, args.backend)
    if args.backend == 'api' and not ai.setting('ANTHROPIC_API_KEY'):
        raise SystemExit('.env에 ANTHROPIC_API_KEY가 없습니다. --backend cli로 PC의 Claude Code를 쓸 수 있습니다.')
    if args.show or args.dry_run:
        with open(ai.PROMPT_FILE, encoding='utf-8') as f:
            rules = f.read()
        sizes = []
        for case in cases:
            if args.show and case['id'] != args.show:
                continue
            state, history = build_state(case, maps)
            _, _, _, prompt = call(case['message'], state, history, show_only=True)
            sizes.append(len(prompt))
            if args.show:
                print('## 기대\n' + json.dumps(case['expect'], ensure_ascii=False, indent=1) + '\n\n' + prompt)
                return
        if args.show:
            raise SystemExit('그런 요청이 없습니다: ' + args.show)
        calls = len(cases) * args.repeat
        print('요청 %d개 × %d번 = 호출 %d번' % (len(cases), args.repeat, calls))
        print('지침(ai_prompt.md) %d자 + 상태와 말 평균 %d자(최대 %d자)를 매번 보냄' % (len(rules), statistics.mean(sizes), max(sizes)))
        print('모델: %s, 호출 경로: %s' % (ai.setting('MAP_AI_MODEL', 'claude-sonnet-5-5'),
                                     'Claude API' if ai.setting('ANTHROPIC_API_KEY') else 'PC의 Claude Code(claude -p)'))
        return

    model = ai.setting('MAP_AI_MODEL', 'claude-sonnet-5-5')
    path = 'Claude API' if ai.setting('ANTHROPIC_API_KEY') else 'PC의 Claude Code(claude -p)'
    jobs = [(case, round_) for round_ in range(1, args.repeat + 1) for case in cases]
    print('모델 %s, %s로 %d번 부릅니다.' % (model, path, len(jobs)), flush=True)
    runs, tally = [], {'ok': 0, 'bad': 0}

    def one(job):
        case, round_ = job
        if tally['bad'] >= 5 and not tally['ok']:    # 키나 로그인이 잘못됐으면 계속 부르지 않는다
            return {'id': case['id'], 'round': round_, 'error': '앞의 호출이 모두 실패해서 건너뜀'}
        state, history = build_state(case, maps)
        try:
            _, raw_text, seconds, _ = call(case['message'], state, history)
        except RuntimeError as err:
            tally['bad'] += 1
            return {'id': case['id'], 'round': round_, 'error': str(err)}
        tally['ok'] += 1
        return grade(case, maps, raw_text, seconds, round_)

    with ThreadPoolExecutor(max(1, args.workers)) as pool:
        for number, run in enumerate(pool.map(one, jobs), 1):
            runs.append(run)
            mark = 'ERR' if 'error' in run else ('O' if run['pass'] else 'X')
            print('[%d/%d] %-3s %s #%d' % (number, len(jobs), mark, run['id'], run['round']), flush=True)
    meta = {'날짜': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), '모델': model, '호출 경로': path, '지침': prompt_version(),
            '평가 세트': '%s (요청 %d개)' % (os.path.relpath(CASES_FILE, ROOT).replace(os.sep, '/'), len(cases)), '반복': args.repeat}
    print()
    print(write_outputs(folder, runs, cases, meta))
    print('\n저장:', folder)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    main()
