"""맵 편집 화면. 실행하면 브라우저가 열린다: python app.py"""
import base64
import binascii
import json
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from generate import Painter, generate, load_scheme
from sturgeon_core.common import ANY_TEXT, parse_level
from sturgeon_core.images import read_image
from sturgeon_core.learn import learn

ROOT = os.path.dirname(os.path.abspath(__file__))
BASIC = load_scheme([os.path.join(ROOT, 'samples', 'mario-1-1-generic.lvl')])
BASIC_ROWS = 14
TIME_LIMIT = 60
MAX_BODY = 30_000_000
MAX_CELLS = 6000
PORT = 8765

# 화면에서 조절하는 타일. 구멍은 맨 아래 줄의 빈 칸이다.
CONTROLS = {'item': 'Q?', 'gap': '-', 'brick': 'S', 'pipe': '<', 'enemy': 'E'}

busy = threading.Lock()


def get_sample(sample):
    """(학습 결과, 세로 칸 수, 그림을 입히는 Painter 또는 None). sample은 lvl 글자(texts)와 같은 크기의 그림 번호(grid). 없으면 기본 샘플."""
    if not sample:
        return BASIC, BASIC_ROWS, None
    texts, grid = sample['texts'], sample['grid']
    check_level(texts)
    if [len(row) for row in grid] != [len(row) for row in texts]:
        raise ValueError
    return learn([texts]), len(texts), Painter(texts, grid)


def check_level(level):
    rows, cols = len(level), len(level[0])
    if not 4 <= rows <= 32 or cols < 8 or rows * cols > MAX_CELLS:
        raise RuntimeError('lvl은 세로 4~32칸, 가로 8칸 이상이어야 합니다. 이 파일은 %d열 %d행입니다.' % (cols, rows))


def make_map(req):
    """화면의 요청으로 맵을 만든다.

    section=[시작 열, 끝 열]이 있으면 tiles(와 images)에서 그 구간만 새로 만들고 나머지는 그대로 둔다.
    """
    scheme, rows, painter = get_sample(req.get('sample'))
    cols = int(req['cols'])
    if not 16 <= cols <= 64:
        raise RuntimeError('맵 길이는 16~64열이어야 합니다.')
    c0, c1 = 0, cols
    level = keep = None
    if req.get('section'):
        c0, c1 = (int(value) for value in req['section'])
        tiles = req['tiles']
        if len(tiles) != rows or any(len(row) != cols for row in tiles) or not 0 <= c0 < c1 <= cols:
            raise RuntimeError('선택한 구간이 맵과 맞지 않습니다.')
        level = [[ANY_TEXT if c0 <= cc < c1 else text for cc, text in enumerate(row)] for row in tiles]
        if painter:
            keep = [[None if c0 <= cc < c1 else image for cc, image in enumerate(row)] for row in req['images']]

    counts = []
    for name, value in req.get('counts', {}).items():
        text, value = CONTROLS[name], int(value)
        # 정확한 개수는 불가능할 때가 많아서(구멍은 2칸부터) 2개까지 여유를 둔다
        counts.append((text, value, value + 2 if value else 0, (rows - 1 if name == 'gap' else 0, c0, rows, c1)))

    seed = max(1, int(req['seed']))
    result = generate(scheme, rows, cols, seed=seed, counts=counts, level=level,
                      section=(c0, c1), keep_heights=bool(req.get('keepHeight')),
                      safe_start=min(max(0, int(req.get('safeStart', 0))), 16), time_limit=TIME_LIMIT)
    if result and painter:
        result['images'] = painter.paint(result['tiles'], seed, keep)
    return result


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
        if not self._is_local() or self.path != '/':
            return self._json(404, {'error': '없는 주소입니다.'})
        with open(os.path.join(ROOT, 'web', 'index.html'), 'rb') as f:
            self._send(200, f.read(), 'text/html')

    def do_POST(self):
        is_json = self.headers.get('Content-Type', '').startswith('application/json')
        if not self._is_local() or not is_json or self.path not in ('/api/generate', '/api/sample'):
            return self._json(404, {'error': '없는 주소입니다.'})
        length = int(self.headers.get('Content-Length', 0))
        if length > MAX_BODY:
            self.close_connection = True
            return self._json(413, {'error': '파일이 너무 큽니다. 20MB보다 작은 이미지를 올려 주세요.'})
        body = self.rfile.read(length)
        if not busy.acquire(blocking=False):
            return self._json(409, {'error': '이미 맵을 만들고 있습니다. 끝난 뒤 다시 눌러 주세요.'})
        try:
            req = json.loads(body)
            if self.path == '/api/sample':
                level = parse_level(req['level'])
                check_level(level)
                return self._json(200, read_image(base64.b64decode(req['image']), level))
            result = make_map(req)
            if result is None:
                self._json(422, {'error': '조건을 모두 만족하는 맵이 없습니다. 타일 수를 줄이거나 구간을 넓혀 주세요.'})
            else:
                self._json(200, result)
        except TimeoutError:
            self._json(422, {'error': '%d초 안에 찾지 못했습니다. 난수 번호를 바꾸거나 맵을 줄여 주세요.' % TIME_LIMIT})
        except RuntimeError as err:
            self._json(422, {'error': str(err)})
        except (KeyError, IndexError, TypeError, ValueError, binascii.Error):
            self._json(400, {'error': '요청 형식이 잘못됐습니다.'})
        finally:
            busy.release()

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
