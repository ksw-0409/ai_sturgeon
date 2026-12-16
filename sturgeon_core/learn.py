"""1단계: 샘플 레벨에서 타일, 패턴, 분포를 뽑는다. (원본 input2tile.py + tile2scheme.py)"""
from .common import VOID, check

# (입력 위치들, 출력 위치들). 입력에 이 타일이 오면 출력에는 샘플에서 본 조합만 올 수 있다.
PATTERNS = {
    'nbr-2': [([(0, 0)], [(0, 1)]),
              ([(0, 0)], [(1, 0)])],
    'nbr-l': [([(0, 0)], [(0, 1)]),
              ([(0, 0)], [(1, 1)]),
              ([(0, 0)], [(1, 0)])],
    'nbr-plus': [([(0, 0)], [(0, 1)]),
                 ([(0, 0)], [(1, 0)]),
                 ([(0, 0)], [(0, -1)]),
                 ([(0, 0)], [(-1, 0)])],
    'ring': [([(0, 0)],
              [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)])],
    'diamond': [([(0, 0)],
                 [(-2, 0), (-1, -1), (-1, 0), (-1, 1), (0, -2), (0, -1), (0, 1), (0, 2),
                  (1, -1), (1, 0), (1, 1), (2, 0)])],
}


class Scheme:
    """샘플에서 학습한 결과."""
    def __init__(self):
        self.tile_to_text = {}   # 타일 번호 -> 글자 (그림 맵이면 그림 번호)
        self.tile_heights = {}   # 타일 번호 -> 샘플에서 나온 높이들 (맨 아래 줄이 0)
        self.patterns = {}       # 입력 틀 -> 입력 타일 -> 출력 틀 -> 출력 타일들
        self.range = None        # 패턴 범위 (dr_lo, dr_hi, dc_lo, dc_hi)
        self.divs = None         # 분포를 잴 구역 수 (행, 열)
        self.dist = {}           # 구역 -> 타일 -> 비율

    def tiles_with(self, texts):
        return [tile for tile, text in self.tile_to_text.items() if text in texts]


def learn(text_levels, pattern='ring', divs=(1, 1)):
    """글자 맵들을 학습한다. 글자 대신 그림 번호가 든 맵도 된다."""
    check(pattern in PATTERNS, '알 수 없는 패턴: ' + pattern)
    si = Scheme()

    # 타일 추출
    text_to_tile = {}
    levels = [[[text_to_tile.setdefault(text, len(text_to_tile)) for text in row] for row in text_level]
              for text_level in text_levels]
    si.tile_to_text = {tile: text for text, tile in text_to_tile.items()}

    for level in levels:
        for rr, row in enumerate(level):
            for tile in row:
                si.tile_heights.setdefault(tile, set()).add(len(level) - 1 - rr)

    # 패턴 추출
    templates = [(tuple(t_in), tuple(t_out)) for t_in, t_out in PATTERNS[pattern]]
    deltas = [(0, 0)] + [d for t_in, t_out in templates for d in t_in + t_out]
    si.range = (min(dr for dr, _ in deltas), max(dr for dr, _ in deltas),
                min(dc for _, dc in deltas), max(dc for _, dc in deltas))
    dr_lo, dr_hi, dc_lo, dc_hi = si.range

    for level in levels:
        rows, cols = len(level), len(level[0])

        def tiles_at(rr, cc, template):
            return tuple(level[rr + dr][cc + dc] if 0 <= rr + dr < rows and 0 <= cc + dc < cols else VOID
                         for dr, dc in template)

        for rr in range(-dr_hi, rows - dr_lo):
            for cc in range(-dc_hi, cols - dc_lo):
                for t_in, t_out in templates:
                    outs = si.patterns.setdefault(t_in, {}).setdefault(tiles_at(rr, cc, t_in), {}).setdefault(t_out, {})
                    outs[tiles_at(rr, cc, t_out)] = None

    # 타일 분포
    si.divs = tuple(divs)
    for dr in range(divs[0]):
        for dc in range(divs[1]):
            count = {tile: 0 for tile in si.tile_to_text}
            for level in levels:
                rows, cols = len(level), len(level[0])
                for rr in range(rows * dr // divs[0], rows * (dr + 1) // divs[0]):
                    for cc in range(cols * dc // divs[1], cols * (dc + 1) // divs[1]):
                        count[level[rr][cc]] += 1
            total = sum(count.values())
            check(total > 0, '샘플이 구역 수보다 작음')
            si.dist[(dr, dc)] = {tile: num / total for tile, num in count.items()}

    return si
