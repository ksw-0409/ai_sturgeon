"""맵 생성 실행 파일. 사용법은 README.md 참고."""
import argparse
import json
import os
import sys
import time

from sturgeon_core.common import GOAL_TEXT, START_TEXT, level_to_str, read_level
from sturgeon_core.generator import Generator
from sturgeon_core.learn import PATTERNS, learn
from sturgeon_core.moves import MOVES


def parse_area(text):
    parts = [int(part) for part in text.split(',')]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError('영역은 행시작,열시작,행끝,열끝')
    return tuple(parts)


def load_scheme(sample_files, pattern='ring', divs=(1, 1)):
    return learn([read_level(name) for name in sample_files], pattern, divs)


def generate(scheme, rows, cols, seed=1, pattern_soft=False, use_dist=True, move='platform', ends=4,
             counts=(), more=(), less=(), level=None,
             section=None, keep_heights=False, safe_start=0, time_limit=120):
    """학습 결과(scheme)로 맵 하나를 만든다. 조건에 맞는 맵이 없으면 None, time_limit초 안에 못 찾으면 TimeoutError.

    counts: (타일, 최소, 최대, 영역 또는 None) 목록
    more, less: (타일, 영역 또는 None) 목록
    level: 일부가 정해진 맵. ','인 칸만 새로 만든다.
    section: (시작 열, 끝 열). 아래 두 조건을 이 구간에만 적용한다. 없으면 맵 전체
    keep_heights: 타일을 샘플과 같은 높이에만 놓는다
    safe_start: 시작에서 이 칸 수 안에는 구멍과 적이 없다. 0이면 끔
    """
    gen = Generator(scheme, rows, cols, seed)
    gen.add_patterns(10000 if pattern_soft else None)
    if use_dist:
        # 직접 조절하는 타일까지 분포를 맞추면 두 조건이 싸워서 매우 느려진다
        gen.add_distribution(skip_texts=''.join(item[0] for item in [*counts, *more, *less]))
    if move != 'none':
        gen.add_reachability(MOVES[move](), ends, ends)
    for texts, lo, hi, area in counts:
        gen.add_count(texts, lo, hi, area)
    for texts, area in more:
        gen.add_prefer(texts, area, more=True)
    for texts, area in less:
        gen.add_prefer(texts, area, more=False)
    if keep_heights:
        gen.add_heights(section)
    if safe_start:
        gen.add_safe_start(safe_start, section)
    if level is not None:
        gen.add_level(level)

    if not gen.solve(time_limit):
        return None
    return {
        'width': cols, 'height': rows, 'seed': seed,
        'tiles': [''.join(row) for row in gen.get_level()],
        'path': gen.get_path(),
    }


class Painter:
    """글자 맵에 그림을 입힌다. 원본이 마리오 맵에 쓴 2단계 방식의 두 번째 단계다.

    샘플의 같은 위치에서 글자와 그림을 짝지어, 글자마다 쓸 수 있는 그림을 알아낸다.
    """
    def __init__(self, texts, images):
        divs = min(7, len(texts)), min(10, len(texts[0]))
        self._scheme = learn([images], 'nbr-l', divs)
        self._images = {}
        for text_row, image_row in zip(texts, images):
            for text, image in zip(text_row, image_row):
                self._images.setdefault(self._kind(text), set()).add(image)

    @staticmethod
    def _kind(text):
        return '-' if text in (START_TEXT, GOAL_TEXT) else text    # 시작과 끝은 빈 칸처럼 그린다

    def paint(self, tiles, seed=1, keep=None, time_limit=30):
        """칸별 그림 번호. keep[행][열]이 None이 아니면 그 그림을 그대로 쓴다."""
        allowed = [[self._images[self._kind(text)] for text in row] for row in tiles]
        if keep is not None:
            allowed = [[ok if image is None else {image} for ok, image in zip(*rows)] for rows in zip(allowed, keep)]
        # 샘플처럼 이어지는 그림이 없으면, 어색한 곳을 최소로 하며 입힌다
        for weight in (None, 10000):
            gen = Generator(self._scheme, len(tiles), len(tiles[0]), seed, allowed)
            gen.add_patterns(weight)
            gen.add_distribution()
            try:
                if gen.solve(time_limit):
                    return gen.get_level()
            except TimeoutError:
                pass
        raise TimeoutError


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='샘플 맵을 학습해 새 맵을 만든다.')
    ap.add_argument('--sample', nargs='+', default=['samples/mario-1-1-generic.lvl'], help='학습할 샘플 맵')
    ap.add_argument('--size', type=int, nargs=2, default=[14, 32], metavar=('행', '열'))
    ap.add_argument('--seed', type=int, default=1, help='1 이상. 같은 값이면 같은 맵')
    ap.add_argument('--out', default='output/map', help='저장할 이름 (확장자 제외)')
    ap.add_argument('--pattern', choices=PATTERNS, default='ring')
    ap.add_argument('--pattern-soft', action='store_true', help='샘플에 없는 조합도 최소한으로 허용')
    ap.add_argument('--divs', type=int, nargs=2, default=[1, 1], metavar=('행', '열'), help='분포를 따로 잴 구역 수')
    ap.add_argument('--no-dist', action='store_true', help='타일 분포를 맞추지 않음 (빠름)')
    ap.add_argument('--move', choices=[*MOVES, 'none'], default='platform', help='이동 규칙')
    ap.add_argument('--ends', type=int, default=4, help='시작과 끝을 둘 양쪽 가장자리 열 수')
    ap.add_argument('--count', nargs='+', action='append', default=[], metavar='값', help='타일 최소 최대 [영역]')
    ap.add_argument('--more', nargs='+', action='append', default=[], metavar='값', help='타일 [영역]')
    ap.add_argument('--less', nargs='+', action='append', default=[], metavar='값', help='타일 [영역]')
    ap.add_argument('--safe-start', type=int, default=0, metavar='칸', help='시작에서 이 칸 수 안에는 구멍과 적을 두지 않음')
    ap.add_argument('--level', help='일부가 정해진 레벨 틀 (쉼표 칸만 새로 만듦)')
    ap.add_argument('--time', type=float, default=120, help='최대 풀이 시간(초)')
    args = ap.parse_args()
    if args.seed < 1:
        ap.error('--seed는 1 이상')

    try:
        counts = [(c[0], int(c[1]), int(c[2]), parse_area(c[3]) if len(c) > 3 else None) for c in args.count]
        more = [(m[0], parse_area(m[1]) if len(m) > 1 else None) for m in args.more]
        less = [(m[0], parse_area(m[1]) if len(m) > 1 else None) for m in args.less]
    except (IndexError, ValueError, argparse.ArgumentTypeError) as err:
        ap.error('--count, --more, --less 값을 확인하세요: %s' % err)

    began = time.time()
    try:
        result = generate(load_scheme(args.sample, args.pattern, args.divs), *args.size, seed=args.seed,
                          pattern_soft=args.pattern_soft, use_dist=not args.no_dist, move=args.move, ends=args.ends,
                          counts=counts, more=more, less=less, safe_start=args.safe_start,
                          level=read_level(args.level) if args.level else None, time_limit=args.time)
    except TimeoutError:
        sys.exit('%g초 안에 맵을 찾지 못했습니다. 맵을 줄이거나 --seed를 바꿔 보세요.' % args.time)
    except (RuntimeError, OSError) as err:
        sys.exit('오류: %s' % err)
    if result is None:
        sys.exit('조건을 모두 만족하는 맵이 없습니다. 조건을 줄이거나 맵을 키워 보세요.')

    print('\n'.join(result['tiles']))
    print('%.1f초' % (time.time() - began))
    os.makedirs(os.path.dirname(args.out) or '.', exist_ok=True)
    with open(args.out + '.json', 'wt', encoding='utf-8') as f:
        # 타일은 줄마다, 나머지는 한 줄로 적어 눈으로 읽기 쉽게 한다
        rows = ',\n'.join('    ' + json.dumps(row) for row in result['tiles'])
        rest = ''.join(',\n  "%s": %s' % (key, json.dumps(result[key])) for key in ('width', 'height', 'seed', 'path'))
        f.write('{\n  "tiles": [\n%s\n  ]%s\n}\n' % (rows, rest))
    with open(args.out + '.lvl', 'wt', encoding='utf-8', newline='\n') as f:
        f.write(level_to_str(result['tiles']) + '\n')
    print('저장: %s.json, %s.lvl' % (args.out, args.out))


if __name__ == '__main__':
    main()
