"""맵 편집 화면. 실행하면 브라우저가 열린다: python app.py"""
import base64
import binascii
import json
import os
import random
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ai
from generate import Painter, find_samples, generate, platform_problems
from sturgeon_core.common import ANY_TEXT, EMPTY_TEXT, ENEMY_TEXT, GOAL_TEXT, GROUND_TEXT, OPEN_TEXTS, START_TEXT, parse_level, read_level
from sturgeon_core.generator import HILL
from sturgeon_core.images import read_image
from sturgeon_core.learn import learn

ROOT = os.path.dirname(os.path.abspath(__file__))
TIME_LIMIT = 60
VARIED_TIME = 25    # 다양하게 만들기를 시도하는 최대 시간(초)
MAX_BODY = 30_000_000
MAX_CELLS = 6000
PORT = 8765

# 화면에서 조절하는 타일. 구멍은 맨 아래 줄의 빈 칸이다.
# 쌓인 땅(block)은 바닥 줄을 뺀 땅 타일이고, 끝 깃발 받침이 있는 자리는 세지 않는다.
CONTROLS = {'item': 'Q?', 'gap': '-', 'brick': 'S', 'pipe': '<', 'enemy': 'E', 'block': GROUND_TEXT}
ENDS = 4    # 시작과 끝이 놓이는 양쪽 가장자리 열 수

busy = threading.Lock()
chatting = threading.Lock()


def get_sample(sample):
    """(학습 결과, 세로 칸 수, 그림을 입히는 Painter 또는 None). sample은 lvl 글자(texts)와 같은 크기의 그림 번호(grid). grid가 없으면 그림 없이 글자 맵만 만든다."""
    if not sample:
        raise RuntimeError('왼쪽 위에서 같은 맵의 이미지와 lvl을 먼저 골라 주세요.')
    texts, grid = sample['texts'], sample.get('grid')
    check_level(texts)
    if not grid:
        return learn([texts]), len(texts), None
    if [len(row) for row in grid] != [len(row) for row in texts]:
        raise ValueError
    return learn([texts]), len(texts), Painter(texts, grid)


def basic_sample():
    """처음에 보여 줄 샘플. samples 폴더에서 이름이 같은 이미지와 lvl 한 쌍을 찾는다. 없거나 잘못됐으면 이유를 돌려준다."""
    for image, level in find_samples():
        if image:
            try:
                rows = read_level(level)
                check_level(rows)
                with open(image, 'rb') as f:
                    return {**read_image(f.read(), rows), 'imageFile': os.path.basename(image), 'levelFile': os.path.basename(level)}
            except (RuntimeError, OSError, ValueError) as err:
                return {'error': '%s: %s' % (os.path.basename(level), err)}
    return {'error': 'samples 폴더에 이름이 같은 이미지와 lvl이 없습니다. 왼쪽 위에서 같은 맵의 이미지와 lvl을 골라 주세요.'}


def check_level(level):
    rows, cols = len(level), len(level[0])
    if not 4 <= rows <= 32 or cols < 8 or rows * cols > MAX_CELLS:
        raise RuntimeError('lvl은 세로 4~32칸, 가로 8칸 이상이어야 합니다. 이 파일은 %d열 %d행입니다.' % (cols, rows))


def make_map(req):
    """화면의 요청으로 맵을 만든다.

    area=[행 시작, 열 시작, 행 끝, 열 끝]이 있으면 tiles(와 images)에서 그 직사각형만 새로 만들고 나머지는 그대로 둔다.
    keep이 참이면 tiles를 되도록 유지하며 조건에 안 맞는 칸만 바꾼다.
    """
    scheme, rows, painter = get_sample(req.get('sample'))
    cols = int(req['cols'])
    if not 16 <= cols <= 64:
        raise RuntimeError('맵 길이는 16~64열이어야 합니다.')
    area = 0, 0, rows, cols
    tiles = old = None
    if req.get('keep'):
        old = req['tiles']
        if len(old) != rows:
            raise RuntimeError('유지할 맵의 높이가 샘플과 다릅니다.')
    if req.get('area'):
        area = tuple(int(value) for value in req['area'])
        tiles = req['tiles']
        if (len(tiles) != rows or any(len(row) != cols for row in tiles)
                or not (0 <= area[0] < area[2] <= rows and 0 <= area[1] < area[3] <= cols)):
            raise RuntimeError('선택한 구역이 맵과 맞지 않습니다.')
    r0, c0, r1, c1 = area

    keep_heights, free_heights = bool(req.get('keepHeight')), ''
    counts = []
    for name, value in req.get('counts', {}).items():
        text, value = CONTROLS[name], int(value)
        if name == 'gap' and r1 < rows:
            if value:
                raise RuntimeError('구멍은 맨 아래 줄에 생깁니다. 구역을 맨 아래 줄까지 넓혀 주세요.')
            continue
        where = rows - 1 if name == 'gap' else r0, c0, r1, c1
        if name == 'block':
            where = [one for one in ((r0, c0, min(r1, rows - 2), c1), (max(r0, rows - 2), c0, min(r1, rows - 1), min(c1, cols - ENDS)))
                     if one[0] < one[2] and one[1] < one[3]]
            if not where:
                continue
        counts.append((text, value, value, where))
        heights = {rows - 1 - rr for rr in range(r0, r1)}
        if value and keep_heights and not any(heights & scheme.tile_heights[tile] for tile in scheme.tiles_with(text)):
            free_heights += text    # 고른 구역에 샘플과 같은 높이가 없으면, 그 타일만 높이 규칙에서 뺀다

    seed = max(1, int(req['seed']))
    rule = {key: min(max(0, int(value)), 16) for key, value in req.get('platform', {}).items()}
    platform = (rule.get('min') or 1, rule.get('max') or None, rule.get('gap') or 1)
    if platform[1] and platform[0] > platform[1]:
        raise RuntimeError('플랫폼 최소 크기가 최대 크기보다 큽니다.')
    reach = rule.get('far') or None
    if reach and platform[2] > reach:
        raise RuntimeError('플랫폼 최소 간격이 최대 간격보다 큽니다.')
    # 구역을 골랐으면 구멍 너비를 정하지 않는다
    gap = int(req.get('counts', {}).get('gap') or 0)
    gap_width = (1, None) if tiles or not gap else pit_widths(gap)
    # 정확한 개수로 먼저 풀고, 불가능하면(예: 구멍은 1칸짜리가 없다) 2개까지 더 나오는 것을 허용한다.
    # 그래도 안 되면 구역 둘레 4칸까지 풀어 주되, 거기서는 꼭 필요한 칸만 바꾼다.
    # 경계에 파이프나 계단이 걸쳐 있으면 구역만 바꿔서는 풀 수 없다.
    tries = [(0, 0)]
    varied = None
    if not tiles and not old:    # 새 맵이면 먼저 맵마다 다르게 정해 보고, 안 되면 그 조건을 뺀다
        varied = vary(scheme, rows, cols, seed, req.get('counts', {}))
        tries.insert(0, (0, 0))
    if any(lo for _, lo, _, _ in counts):
        tries.append((2, 0))
    if tiles:
        tries.append((2, 4))
    erased = tiles and old and erase(tiles, area, req.get('counts', {}))
    for number, (extra, wider) in enumerate(tries):
        is_varied = varied is not None and number == 0
        more = varied if is_varied else {'counts': [], 'hill': False}
        free = max(0, r0 - wider), max(0, c0 - wider), min(rows, r1 + wider), min(cols, c1 + wider)
        level, keep = None, old
        if tiles:
            level = [[ANY_TEXT if is_inside(free, rr, cc) else text for cc, text in enumerate(row)] for rr, row in enumerate(tiles)]
            if wider and not old:
                keep = [[ANY_TEXT if is_inside(area, rr, cc) else text for cc, text in enumerate(row)] for rr, row in enumerate(tiles)]
        result = try_generate(is_varied, scheme, rows, cols, seed=seed, ends=ENDS, level=level, keep=keep, hill=more['hill'],
                          counts=[(text, lo, hi + extra if lo else 0, where) for text, lo, hi, where in counts] + more['counts'],
                          area=free, keep_heights=keep_heights, free_heights=free_heights,
                          safe_start=min(max(0, int(req.get('safeStart', 0))), 16), platform=platform, platform_reach=reach,
                          gap_width=gap_width, max_step=rule.get('step') or None)
        if not result and number == 0 and erased:    # 패턴에 안 맞아 못 지우면, 말한 칸만 직접 지우고 갈 수 있는지만 확인한다
            result = generate(scheme, rows, cols, seed=seed, ends=ENDS, level=erased, use_patterns=False, use_dist=False,
                              time_limit=TIME_LIMIT)
        if result:
            # 구역 밖에서 바뀐 칸 수
            result['outside'] = sum(old_text != new_text and not is_inside(area, rr, cc)
                                    for rr, rows_pair in enumerate(zip(tiles or (), result['tiles']))
                                    for cc, (old_text, new_text) in enumerate(zip(*rows_pair)))
            result['freeHeights'] = bool(free_heights)
            result['platformProblems'] = platform_problems(result['tiles'], *platform, reach, area)
            if painter:
                result['images'] = painter.paint(result['tiles'], seed, kept_images(req, result['tiles'], free if tiles else None))
            break
    return result


def erase(tiles, area, counts):
    """지우기만 하는 요청이면 그 칸만 빈 칸으로 바꾼 맵. 지우기가 아니거나 어색한 맵이 되면 None."""
    r0, c0, r1, c1 = area
    floor = len(tiles) - 1
    gap = counts.get('gap')
    if any(counts.get(name) for name in CONTROLS if name != 'gap') or gap not in (None, 0, c1 - c0):
        return None
    gone = ''.join({'pipe': '<>[]'}.get(name, text) for name, text in CONTROLS.items() if name not in ('gap', 'block') and counts.get(name) == 0)
    new = [list(row) for row in tiles]
    for rr in range(r0, r1):
        for cc in range(c0, c1):
            if rr == floor:
                if gap is not None:
                    new[rr][cc] = EMPTY_TEXT if gap else GROUND_TEXT
            elif new[rr][cc] in gone or (counts.get('block') == 0 and new[rr][cc] == GROUND_TEXT
                                         and not (rr == floor - 1 and cc >= len(tiles[0]) - ENDS)):
                new[rr][cc] = EMPTY_TEXT
    for rr in range(floor):
        for cc, text in enumerate(new[rr]):
            below = new[rr + 1][cc]
            if text == ENEMY_TEXT and below in OPEN_TEXTS and tiles[rr + 1][cc] not in OPEN_TEXTS and is_inside(area, rr, cc):
                new[rr][cc] = EMPTY_TEXT    # 딛고 선 땅이 사라진 적
            elif text in (START_TEXT, GOAL_TEXT, ENEMY_TEXT) and below in OPEN_TEXTS and tiles[rr + 1][cc] not in OPEN_TEXTS:
                return None    # 깃발이나 구역 밖의 적이 허공에 뜬다
            elif (text in '<[' and new[rr][cc + 1:cc + 2] != [{'<': '>', '[': ']'}[text]]) or (text in '<>[]' and below not in '[]' + GROUND_TEXT):
                return None    # 파이프가 잘린다
            elif text in '>]' and (cc == 0 or new[rr][cc - 1] != {'>': '<', ']': '['}[text]):
                return None
    return new


def try_generate(is_extra, *args, **options):
    """is_extra(없어도 되는 조건을 더한 시도)면 짧게만 풀어 보고, 시간이 넘어도 다음 시도로 넘어간다."""
    try:
        return generate(*args, **options, time_limit=min(VARIED_TIME, TIME_LIMIT) if is_extra else TIME_LIMIT)
    except TimeoutError:
        if is_extra:
            return None
        raise


def pit_widths(gap):
    """구멍 합계가 gap칸일 때 구멍 하나의 (최소, 최대) 너비. 이 안에서 제각각 나온다.

    막지 않으면 구멍이 하나로 뭉치고(합계 24칸이면 24칸짜리 하나) 시간도 1분을 넘긴다.
    """
    high = min(max(3, 2 + gap // 4), 6)
    return high - 2, high


def vary(scheme, rows, cols, seed, counts):
    """자동으로 둔 타일의 개수를 맵마다 다르게 정하고, 계단이나 파이프가 하나는 나오게 한다.

    엔진에만 맡기면 벌점을 안 받는 가장 적은 개수로 늘 똑같이 나오고, 어려운 맵은 평평해진다.
    """
    rng = random.Random(seed)
    result = {'counts': [], 'hill': False}
    ratios = scheme.dist[(0, 0)]
    for name, low, high in (('item', 1, 2.5), ('brick', 1, 2.5), ('enemy', 0.5, 1.5)):    # 샘플 평균의 몇 배까지
        tiles = scheme.tiles_with(CONTROLS[name])
        if name not in counts and tiles:
            usual = sum(ratios[tile] for tile in tiles) * rows * cols
            value = round(usual * rng.uniform(low, high))
            result['counts'].append((CONTROLS[name], value, value, None))
    kinds = []
    if 'block' not in counts and any(scheme.tile_heights[tile] & set(HILL) for tile in scheme.tiles_with(GROUND_TEXT)):
        kinds.append('hill')
    if 'pipe' not in counts and scheme.tiles_with(CONTROLS['pipe']):
        kinds.append('pipe')
    # 구멍과 적이 땅을 많이 차지하면 계단과 파이프가 들어갈 자리가 없다.
    is_crowded = (int(counts.get('gap', 0)) + int(counts.get('enemy', 0))) > cols * 0.45
    kind = rng.choice(kinds) if kinds and not is_crowded else None
    if kind == 'hill':
        result['hill'] = True
    elif kind == 'pipe':
        result['counts'].append((CONTROLS['pipe'], 1, 1 + cols // 24, None))
    return result


def is_inside(area, rr, cc):
    return area[0] <= rr < area[2] and area[1] <= cc < area[3]


def kept_images(req, tiles, area):
    """그대로 쓸 그림 번호. 새로 그릴 칸은 None. 구역 밖은 모두, 이전 맵을 유지할 때는 주변까지 안 바뀐 칸만 그대로 쓴다."""
    if not area and not req.get('keep'):
        return None
    old, images = req['tiles'], req['images']

    def is_same(rr, cc):
        return all(not (0 <= r < len(tiles) and 0 <= c < len(tiles[0])) or (c < len(old[r]) and old[r][c] == tiles[r][c])
                   for r in range(rr - 1, rr + 2) for c in range(cc - 1, cc + 2))

    def is_kept(rr, cc):
        return bool(area and not is_inside(area, rr, cc)) or (bool(req.get('keep')) and is_same(rr, cc))
    return [[images[rr][cc] if is_kept(rr, cc) else None for cc in range(len(row))] for rr, row in enumerate(tiles)]


def why_impossible(req):
    """맵이 없을 때 가장 그럴듯한 이유."""
    cols = int(req['cols'])
    _, c0, _, c1 = req.get('area') or (0, 0, 0, cols)
    counts = req.get('counts', {})
    if req.get('area') and int(counts.get('gap', 0)) >= c1 - c0:    # 바닥을 모두 지우는 요청
        if c0 < ENDS or c1 > cols - ENDS:
            return '시작과 끝 깃발이 설 바닥은 남아 있어야 합니다. 양쪽 끝 %d칸을 피해서 골라 주세요.' % ENDS
        return '거기 바닥을 모두 지우면 건너갈 수 없거나, 위에 있는 파이프가 허공에 뜹니다. 파이프도 함께 지우거나 구역을 좁혀 주세요.'
    ground = int(counts.get('gap', 0)) + int(counts.get('enemy', 0))
    if ground * 2 > c1 - c0:    # 여러 조건으로 재 보니 둘의 합이 길이의 절반을 넘으면 대부분 불가능했다
        return '구멍 칸 수와 적 수의 합(%d)이 길이(%d열)의 절반을 넘습니다. 줄이거나 구역을 넓혀 주세요.' % (ground, c1 - c0)
    if req.get('area') and counts.get('enemy'):
        return '그 구역에는 적을 그만큼 놓을 수 없습니다. 적 수를 줄이거나, 구역을 땅 바로 위까지 넓혀 주세요.'
    return '타일 수를 줄이거나 구역을 넓혀 주세요.'


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, kind):
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, data):
        self._send(status, json.dumps(data, ensure_ascii=False).encode('utf-8'), 'application/json')

    def _is_local(self):
        """다른 웹사이트가 이 서버를 부르지 못하게 한다."""
        return self.headers.get('Host', '').rsplit(':', 1)[0] in ('127.0.0.1', 'localhost')

    def do_GET(self):
        if self._is_local() and self.path == '/api/ai':
            return self._json(200, {'problem': ai.status()})
        if self._is_local() and self.path == '/api/basic':
            return self._json(200, basic_sample())
        if not self._is_local() or self.path != '/':
            return self._json(404, {'error': '없는 주소입니다.'})
        with open(os.path.join(ROOT, 'web', 'index.html'), 'rb') as f:
            self._send(200, f.read(), 'text/html')

    def do_POST(self):
        is_json = self.headers.get('Content-Type', '').startswith('application/json')
        if not self._is_local() or not is_json or self.path not in ('/api/generate', '/api/sample', '/api/chat'):
            return self._json(404, {'error': '없는 주소입니다.'})
        length = int(self.headers.get('Content-Length', 0))
        if length > MAX_BODY:
            self.close_connection = True
            return self._json(413, {'error': '파일이 너무 큽니다. 20MB보다 작은 이미지를 올려 주세요.'})
        body = self.rfile.read(length)
        lock = chatting if self.path == '/api/chat' else busy
        if not lock.acquire(blocking=False):
            return self._json(409, {'error': '앞의 작업이 아직 끝나지 않았습니다. 끝난 뒤 다시 해 주세요.'})
        try:
            req = json.loads(body)
            if self.path == '/api/chat':
                return self._json(200, ai.ask(str(req['message'])[:2000], req['state'], req['history']))
            if self.path == '/api/sample':
                level = parse_level(req['level'])
                check_level(level)
                return self._json(200, read_image(base64.b64decode(req['image']), level))
            result = make_map(req)
            if result is None:
                self._json(422, {'error': '조건을 모두 만족하는 맵이 없습니다. ' + why_impossible(req)})
            else:
                self._json(200, result)
        except TimeoutError:
            self._json(422, {'error': '%d초 안에 찾지 못했습니다. 난수 번호를 바꾸거나 맵을 줄여 주세요.' % TIME_LIMIT})
        except RuntimeError as err:
            self._json(422, {'error': str(err)})
        except (KeyError, IndexError, TypeError, ValueError, binascii.Error):
            self._json(400, {'error': '요청 형식이 잘못됐습니다.'})
        finally:
            lock.release()

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False    # Windows에서 같은 포트로 두 번 실행되는 것을 막는다
    daemon_threads = True


def main():
    try:
        server = Server(('127.0.0.1', PORT), Handler)
    except OSError:
        server = Server(('127.0.0.1', 0), Handler)
    url = 'http://127.0.0.1:%d/' % server.server_address[1]
    print('맵 편집기: %s  (끝내려면 Ctrl+C)' % url)
    if not os.environ.get('NO_BROWSER'):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
