"""맵 생성 실행 파일. 사용법은 README.md 참고."""
import argparse
import json
import os
import sys
import time
from itertools import groupby

from sturgeon_core.common import GOAL_TEXT, OPEN_TEXTS, START_TEXT, level_to_str, read_level
from sturgeon_core.generator import Generator
from sturgeon_core.learn import PATTERNS, learn
from sturgeon_core.moves import MOVES


def parse_area(text):
    parts = [int(part) for part in text.split(',')]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError('영역은 행시작,열시작,행끝,열끝')
    return tuple(parts)


def find_samples():
    """samples 폴더의 (이미지 또는 None, lvl) 목록. 이미지는 lvl과 이름이 같은 파일이다. 이름순, 이미지가 있는 것부터."""
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'samples')
    found = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        stem, kind = os.path.splitext(os.path.join(folder, name))
        if kind.lower() == '.lvl':
            images = [stem + end for end in ('.png', '.jpg', '.jpeg') if os.path.exists(stem + end)]
            found.append((images[0] if images else None, os.path.join(folder, name)))
    return sorted(found, key=lambda pair: pair[0] is None)


def load_scheme(sample_files, pattern='ring', divs=(1, 1)):
    return learn([read_level(name) for name in sample_files], pattern, divs)


def generate(scheme, rows, cols, seed=1, pattern_soft=False, use_patterns=True, use_dist=True, move='platform', ends=4,
             counts=(), more=(), less=(), level=None, keep=None,
             area=None, keep_heights=False, free_heights='', safe_start=0, platform=(1, None, 1),
             platform_reach=None, gap_width=(1, None), hill=False, max_step=None, max_wall=None, time_limit=120):
    """학습 결과(scheme)로 맵 하나를 만든다. 조건에 맞는 맵이 없으면 None, time_limit초 안에 못 찾으면 TimeoutError.

    counts: (타일, 최소, 최대, 영역 또는 None) 목록
    more, less: (타일, 영역 또는 None) 목록
    level: 일부가 정해진 맵. ','인 칸만 새로 만든다.
    keep: 되도록 유지할 이전 맵(','인 칸은 제외). 조건에 안 맞는 칸만 최소로 바뀐다. 타일 분포는 맞추지 않는다
    area: (행 시작, 열 시작, 행 끝, 열 끝) 또는 겹치지 않는 직사각형의 목록. 아래 조건을 이 구역에만 적용한다. 없으면 맵 전체
    keep_heights: 타일을 샘플과 같은 높이에만 놓는다. free_heights에 적은 타일은 예외
    safe_start: 시작에서 이 칸 수 안에는 구멍과 적이 없다. 0이면 끔
    platform: 플랫폼의 (최소 크기, 최대 크기 또는 None, 최소 간격)
    platform_reach: 같은 높이의 이웃한 플랫폼 사이 최대 간격. 되도록 지킨다. 없으면 제한 없음
    gap_width: 구멍 하나의 (최소 너비, 최대 너비 또는 None)
    hill: 계단처럼 땅에서 솟은 곳을 하나 이상 만든다
    max_step: 공중에서 한 번에 오르내릴 수 있는 높이. 없으면 제한 없음
    max_wall: 오른쪽으로 갈 때 앞을 막는 벽의 최대 높이. 없으면 제한 없음
    """
    gen = Generator(scheme, rows, cols, seed)
    if use_patterns:
        gen.add_patterns(10000 if pattern_soft else None, level)
    if keep is not None:
        gen.add_keep(keep)
    elif use_dist:
        # 직접 조절하는 타일까지 분포를 맞추면 두 조건이 싸워서 매우 느려진다
        gen.add_distribution(skip_texts=''.join(item[0] for item in [*counts, *more, *less]))
    if move != 'none':
        gen.add_reachability(MOVES[move](), ends, ends, max_step)
    for texts, lo, hi, where in counts:
        gen.add_count(texts, lo, hi, where)
    for texts, where in more:
        gen.add_prefer(texts, where, more=True)
    for texts, where in less:
        gen.add_prefer(texts, where, more=False)
    areas = area if isinstance(area, list) else [area]    # 잠근 구간을 뺀 곳은 직사각형 여러 개다
    if keep_heights:
        gen.add_heights(area, free_heights)
    for one in areas:
        if tuple(platform) != (1, None, 1):
            gen.add_platforms(*platform, one)
        if platform_reach:
            gen.add_platform_reach(platform_reach, one)
        if tuple(gap_width) != (1, None):
            gen.add_gap_width(*gap_width, one)
    if max_wall:
        gen.add_wall_limit(max_wall, area)
    if hill:
        gen.add_hill()
    if safe_start:
        gen.add_safe_start(safe_start, area)
    if level is not None:
        gen.add_level(level)

    if not gen.solve(time_limit):
        return None
    return {
        'width': cols, 'height': rows, 'seed': seed,
        'tiles': [''.join(row) for row in gen.get_level()],
        'path': gen.get_path(),
    }


def platform_problems(tiles, min_size=1, max_size=None, min_gap=1, max_gap=None, area=None):
    """(크기가 범위를 벗어난 플랫폼 수, 범위를 벗어난 간격 수). 공중에 뜬 플랫폼만 센다. (C++ ValidatePlatform*)

    area=(행 시작, 열 시작, 행 끝, 열 끝)이 있으면 거기 걸친 것만 센다.
    """
    r0, c0, r1, c1 = area or (0, 0, len(tiles), len(tiles[0]))
    solid = [[text not in OPEN_TEXTS + START_TEXT + GOAL_TEXT for text in row] for row in tiles]
    sizes = gaps = 0
    for rr, (row, below) in enumerate(zip(solid, solid[1:])):
        if not r0 <= rr < r1:
            continue
        blank = None    # 마지막 막힌 칸 뒤로 이어진 빈 칸 수
        for is_solid, group in groupby(range(len(row)), key=row.__getitem__):
            cells = list(group)
            if not is_solid:
                blank = cells
                continue
            if not any(below[cc] for cc in cells) and cells[-1] >= c0 and cells[0] < c1:
                sizes += len(cells) < min_size or (max_size is not None and len(cells) > max_size)
            if blank and blank[0] > 0 and blank[-1] >= c0 and blank[0] < c1 and (len(blank) < min_gap or (max_gap and len(blank) > max_gap)):
                gaps += not (below[blank[0] - 1] or below[cells[0]])
    return sizes, gaps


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
                if text not in (START_TEXT, GOAL_TEXT):    # 캐릭터나 깃발 그림을 빈 칸에 쓰지 않게 뺀다
                    self._images.setdefault(text, set()).add(image)
        # 이미지에는 안 보이는 숨은 블록이 lvl에 있으면 빈 칸 그림을 블록 그림으로 배운다. 다른 그림이 있으면 그것만 쓴다
        blank = self._images.get('-', set())
        for text, found in self._images.items():
            if text != '-' and found - blank:
                found -= blank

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
    ap.add_argument('--sample', nargs='+', default=[level for _, level in find_samples()[:1]], help='학습할 샘플 맵. 없으면 samples 폴더의 첫 lvl')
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
    ap.add_argument('--platform', type=int, nargs=2, metavar=('최소', '최대'), help='플랫폼 크기 범위. 최대 0은 제한 없음')
    ap.add_argument('--platform-gap', type=int, default=1, metavar='칸', help='플랫폼 사이 최소 간격')
    ap.add_argument('--gap-width', type=int, nargs=2, metavar=('최소', '최대'), help='구멍 하나의 너비 범위. 최대 0은 제한 없음')
    ap.add_argument('--max-step', type=int, metavar='칸', help='공중에서 한 번에 오르내릴 수 있는 높이')
    ap.add_argument('--max-wall', type=int, metavar='칸', help='오른쪽으로 갈 때 앞을 막는 벽의 최대 높이')
    ap.add_argument('--level', help='일부가 정해진 레벨 틀 (쉼표 칸만 새로 만듦)')
    ap.add_argument('--time', type=float, default=120, help='최대 풀이 시간(초)')
    args = ap.parse_args()
    if not args.sample:
        ap.error('samples 폴더에 lvl이 없습니다. --sample로 학습할 맵을 지정하세요')
    if args.seed < 1:
        ap.error('--seed는 1 이상')

    try:
        counts = [(c[0], int(c[1]), int(c[2]), parse_area(c[3]) if len(c) > 3 else None) for c in args.count]
        more = [(m[0], parse_area(m[1]) if len(m) > 1 else None) for m in args.more]
        less = [(m[0], parse_area(m[1]) if len(m) > 1 else None) for m in args.less]
    except (IndexError, ValueError, argparse.ArgumentTypeError) as err:
        ap.error('--count, --more, --less 값을 확인하세요: %s' % err)

    size = args.platform or (1, 0)
    platform = (size[0], size[1] or None, args.platform_gap)
    if size[1] and size[0] > size[1]:
        ap.error('--platform은 최소가 최대보다 클 수 없습니다')
    width = args.gap_width or (1, 0)
    if width[1] and width[0] > width[1]:
        ap.error('--gap-width는 최소가 최대보다 클 수 없습니다')
    began = time.time()
    try:
        result = generate(load_scheme(args.sample, args.pattern, args.divs), *args.size, seed=args.seed,
                          pattern_soft=args.pattern_soft, use_dist=not args.no_dist, move=args.move, ends=args.ends,
                          counts=counts, more=more, less=less, safe_start=args.safe_start,
                          platform=platform, gap_width=(width[0], width[1] or None), max_step=args.max_step, max_wall=args.max_wall,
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
