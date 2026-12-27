"""2단계: 학습한 규칙과 추가 조건을 제약으로 만들어 맵을 푼다. (원본 util_generator.py + util_custom.py)"""
import math
import random
from collections import deque

from .common import ANY_TEXT, EMPTY_TEXT, ENEMY_TEXT, GOAL_TEXT, GROUND_TEXT, OPEN_TEXTS, START_TEXT, VOID, check
from .solver import Solver

WEIGHT_PATTERN = 10000
WEIGHT_DIST = 1
WEIGHT_CUSTOM = 100
WEIGHT_PLATFORM_SIZE = 2    # 분포 벌점과의 비율은 C++ 연구 코드(분포 10, 크기 20, 간격 10)와 같다
WEIGHT_PLATFORM_GAP = 1
HILL = (2, 3, 4)            # 계단으로 볼 높이. 1은 끝 깃발 받침과 구별이 안 된다
SKY_HEIGHT = 4              # 바닥에서 이 칸 수보다 높은 곳을 공중으로 본다


class Generator:
    def __init__(self, scheme, rows, cols, seed=None, allowed=None):
        """allowed[행][열]은 그 칸에 놓을 수 있는 글자들. 없으면 모든 타일을 놓을 수 있다."""
        self.scheme = scheme
        self.rows = rows
        self.cols = cols
        self.solver = Solver(seed)
        self._vars = {}        # (행, 열) -> 타일 -> 변수
        self._pattern_vars = {}
        self._reach = None
        self._partial = False  # 일부 타일이 고정됐는지
        self._polish = False   # 끝까지 다듬어야 지켜지는 소프트 조건(플랫폼 크기, 간격)이 있는지
        self._quick = False    # 이전 맵을 유지하며 고치는 중인지
        self._open = {}
        self._void = self.solver.make_var()
        self.solver.count([self._void], 1, 1)
        self._add_tiles(random.Random(seed) if seed else None, allowed)

    # ---- 타일 규칙: 칸마다 타일이 정확히 하나

    def _add_tiles(self, rng, allowed):
        row_order, col_order = list(range(self.rows)), list(range(self.cols))
        if rng:
            rng.shuffle(row_order)
            rng.shuffle(col_order)
        for rr in row_order:
            for cc in col_order:
                tiles = [tile for tile, text in self.scheme.tile_to_text.items()
                         if allowed is None or text in allowed[rr][cc]]
                if rng:
                    rng.shuffle(tiles)
                self._vars[(rr, cc)] = {tile: self.solver.make_var() for tile in tiles}
                self.solver.count(self._vars[(rr, cc)].values(), 1, 1)

    # ---- 패턴 규칙: 주변 타일 조합은 샘플에서 본 것만

    def add_patterns(self, weight=None, level=None):
        """level(일부가 정해진 맵)이 있으면 새로 만드는 칸이 걸린 곳만 검사한다. 손으로 지운 곳이 남아 있어도 다른 곳을 고칠 수 있다."""
        dr_lo, dr_hi, dc_lo, dc_hi = self.scheme.range

        def is_fixed(rr, cc):
            return level is not None and all(level[r][c] != ANY_TEXT
                                             for r in range(max(0, rr + dr_lo), min(self.rows, rr + dr_hi + 1))
                                             for c in range(max(0, cc + dc_lo), min(self.cols, cc + dc_hi + 1)))
        for rr in range(-dr_hi, self.rows - dr_lo):
            for cc in range(-dc_hi, self.cols - dc_lo):
                if is_fixed(rr, cc):
                    continue
                for t_in, pattern_ins in self.scheme.patterns.items():
                    options = []
                    for p_in, groups in pattern_ins.items():
                        inst_in = self._place(rr, cc, t_in, p_in)
                        if inst_in is None:
                            continue
                        options.append(inst_in)
                        for t_out, pattern_outs in groups.items():
                            insts = [self._place(rr, cc, t_out, p_out) for p_out in pattern_outs]
                            insts = [inst for inst in insts if inst is not None]
                            var_in = self._pattern_var(inst_in)
                            if insts:
                                self.solver.implies_any(var_in, [self._pattern_var(inst) for inst in insts], weight)
                            else:
                                self.solver.count([var_in], 0, 0, weight)
                    check(len(options) > 0, '놓을 수 있는 패턴이 없음')
                    self.solver.count([self._pattern_var(inst) for inst in options], 1, len(options), weight)

    def _place(self, rr, cc, template, pattern):
        """패턴을 (rr, cc)에 놓는다. 맵 경계나 놓을 수 있는 타일과 맞지 않으면 None."""
        inst = []
        for (dr, dc), tile in zip(template, pattern):
            here = self._vars.get((rr + dr, cc + dc))
            if (here is not None and tile not in here) or (here is None and tile != VOID):
                return None
            inst.append((rr + dr, cc + dc, tile))
        return inst

    def _pattern_var(self, inst):
        key = tuple(sorted(set(inst)))
        if key not in self._pattern_vars:
            lits = [self._void if tile == VOID else self._vars[(rr, cc)][tile] for rr, cc, tile in inst]
            self._pattern_vars[key] = self.solver.make_conj(lits)
        return self._pattern_vars[key]

    # ---- 분포 규칙: 타일 비율을 샘플과 비슷하게 (기본 ±50%)

    def add_distribution(self, weight=WEIGHT_DIST, scale=(0.5, 1.5), skip_texts=()):
        """skip_texts의 타일은 분포를 맞추지 않는다. 개수를 직접 지정한 타일에 쓴다."""
        divs = self.scheme.divs
        for (dr, dc), dist in self.scheme.dist.items():
            rcs = [(rr, cc)
                   for rr in range(self.rows * dr // divs[0], self.rows * (dr + 1) // divs[0])
                   for cc in range(self.cols * dc // divs[1], self.cols * (dc + 1) // divs[1])]
            if not rcs or len(dist) <= 1:
                continue
            for tile, ratio in dist.items():
                if self.scheme.tile_to_text[tile] in skip_texts:
                    continue
                lo = max(0, math.floor(scale[0] * len(rcs) * ratio))
                hi = min(len(rcs), math.ceil(scale[1] * len(rcs) * ratio))
                lits = [self._vars[rc][tile] for rc in rcs if tile in self._vars[rc]]
                self.solver.count(lits, min(lo, len(lits)), hi, weight)

    # ---- 도달 규칙: 시작에서 끝까지 갈 수 있어야 함

    def _open_vars(self):
        """칸 -> 지나갈 수 있는 칸이면 참인 변수."""
        if not self._open:
            tiles = self.scheme.tiles_with(OPEN_TEXTS + START_TEXT + GOAL_TEXT)
            for rc, tile_vars in self._vars.items():
                lits = [tile_vars[tile] for tile in tiles]
                self._open[rc] = self.solver.make_var()
                for lit in lits:
                    self.solver.implies_any(lit, [self._open[rc]])
                self.solver.implies_any(self._open[rc], lits)
        return self._open

    def add_reachability(self, moves, start_cols, goal_cols, max_step=None):
        """시작은 왼쪽 start_cols열, 끝은 오른쪽 goal_cols열 안에 둔다.

        샘플에 시작·끝 타일이 없으면 땅을 딛고 선 빈 칸을 시작과 끝으로 고른다.
        max_step이 있으면 공중에서 공중으로 갈 때 높이 차가 그보다 큰 이동은 못 쓴다.
        """
        solver = self.solver
        nodes = list(self._vars)
        starts = self._end_vars(START_TEXT, lambda cc: cc < start_cols)
        goals = self._end_vars(GOAL_TEXT, lambda cc: cc >= self.cols - goal_cols)
        out_edges = {node: [] for node in nodes}
        in_edges = {node: [] for node in nodes}
        edges = []
        for rr, cc in nodes:
            for dest, need_open, need_closed in moves:
                sky = self.rows - SKY_HEIGHT
                if max_step is not None and rr < sky and rr + dest[0] < sky and abs(dest[0]) > max_step:
                    continue
                cells = [tuple((rr + dr, cc + dc) for dr, dc in part) for part in ((dest,), need_open, need_closed)]
                if all(cell in self._vars for part in cells for cell in part):
                    edge = ((rr, cc), cells[0][0], cells[1], cells[2])
                    edges.append(edge)
                    out_edges[(rr, cc)].append(edge)
                    in_edges[cells[0][0]].append(edge)

        node_var = {node: solver.make_var() for node in nodes}
        edge_var = {edge: solver.make_var() for edge in edges}

        open_tiles = self.scheme.tiles_with(OPEN_TEXTS + START_TEXT + GOAL_TEXT)
        open_var = self._open_vars()
        for ends, text in ((starts, START_TEXT), (goals, GOAL_TEXT)):
            if not self.scheme.tiles_with(text):
                for (rr, cc), var in ends.items():
                    solver.implies_any(var, [open_var[(rr, cc)]])
                    below = self._vars[(rr + 1, cc)]
                    solver.implies_any(var, [below[tile] for tile in self.scheme.tiles_with(GROUND_TEXT)])

        for node in nodes:
            reach = node_var[node]
            outs = [edge_var[edge] for edge in out_edges[node]]
            ins = [edge_var[edge] for edge in in_edges[node]]
            is_start, is_goal = starts.get(node), goals.get(node)

            for edge in out_edges[node]:
                _, dest, need_open, need_closed = edge
                solver.implies_any(-reach, [-edge_var[edge]])
                for cell in need_open + (dest,):
                    solver.implies_any(-open_var[cell], [-edge_var[edge]])
                for cell in need_closed:
                    solver.implies_any(open_var[cell], [-edge_var[edge]])

            # 들어오는 길과 나가는 길은 하나 이하
            solver.count(ins, 0, min(1, len(ins)))
            solver.count(outs, 0, min(1, len(outs)))

            # 시작: 들어오는 길 없음. 시작이 아닌데 들어오는 길이 없으면 도달 불가
            if is_start:
                solver.implies_any(is_start, [reach])
                for var in ins:
                    solver.implies_any(is_start, [-var])
            solver.implies_any(reach, ([is_start] if is_start else []) + ins)

            # 끝: 도달해야 하고 나가는 길 없음
            if is_goal:
                solver.implies_any(is_goal, [reach])
                for var in outs:
                    solver.implies_any(is_goal, [-var])

        self._reach = (starts, goals, open_tiles, out_edges)

    def _end_vars(self, text, col_ok):
        """시작(끝)이 될 수 있는 칸 -> 변수. 그중 정확히 하나만 참이다."""
        tiles = self.scheme.tiles_with(text)
        check(len(tiles) <= 1, "lvl에 '%s'는 하나만 있어야 합니다." % text)
        if not tiles:
            check(len(self.scheme.tiles_with(GROUND_TEXT)) > 0, "lvl에 시작·끝({ })이나 땅(X)이 있어야 합니다.")
        if tiles:
            self.solver.count([self._vars[rc][tile] for rc in self._vars for tile in tiles if not col_ok(rc[1])], 0, 0)
            ends = {rc: self._vars[rc][tiles[0]] for rc in self._vars if col_ok(rc[1])}
        else:
            ends = {(rr, cc): self.solver.make_var() for rr, cc in self._vars if col_ok(cc) and rr < self.rows - 1}
        self.solver.count(ends.values(), 1, 1)
        return ends

    # ---- 추가 조건

    def add_heights(self, area=None, skip_texts=''):
        """타일을 샘플에서 나온 높이에만 놓는다. area=(행 시작, 열 시작, 행 끝, 열 끝)이면 그 안에만 적용한다."""
        for rr, cc in self._area(area):
            height = self.rows - 1 - rr
            self.solver.count([var for tile, var in self._vars[(rr, cc)].items()
                               if height not in self.scheme.tile_heights[tile]
                               and self.scheme.tile_to_text[tile] not in skip_texts], 0, 0)

    def add_count(self, texts, lo, hi, area=None, weight=None):
        """area=(행 시작, 열 시작, 행 끝, 열 끝) 안에서 texts 타일의 개수를 lo~hi로."""
        check(len(self.scheme.tiles_with(texts)) > 0, "샘플에 없는 타일: '%s'" % texts)
        self.solver.count([var for _, _, var in self._area_vars(texts, area)], lo, hi, weight)

    def add_prefer(self, texts, area=None, more=True, weight=WEIGHT_CUSTOM):
        """area 안에서 texts 타일이 되도록 많이(more) 또는 적게 나오게."""
        for rr, cc in self._area(area):
            lits = [self._vars[(rr, cc)][tile] for tile in self.scheme.tiles_with(texts)]
            self.solver.count(lits, int(more), int(more), weight)

    def add_level(self, level, weight=None):
        """level에 적힌 타일을 그대로 쓴다. ','인 칸은 새로 만든다."""
        self._partial = True
        check(len(level) == self.rows and len(level[0]) == self.cols, '레벨 틀의 크기가 다름')
        for rr, cc in self._area(None):
            if level[rr][cc] != ANY_TEXT:
                self.add_count(level[rr][cc], 1, 1, (rr, cc, rr + 1, cc + 1), weight)

    def add_keep(self, level, weight=WEIGHT_DIST):
        """level의 타일을 되도록 유지한다. 길이가 달라도 겹치는 열까지만 맞춘다. 분포 규칙 대신 쓴다."""
        self._quick = True
        check(len(level) == self.rows, '유지할 맵의 높이가 다름')
        for (rr, cc), tile_vars in self._vars.items():
            if cc < len(level[rr]):
                lits = [tile_vars[tile] for tile in self.scheme.tiles_with(level[rr][cc]) if tile in tile_vars]
                if lits:
                    self.solver.count(lits, 1, 1, weight)
                    # 바꿔야 한다면 다른 블록보다 빈 칸으로. 안 그러면 벽돌을 지운 자리에 아이템이 생긴다
                    blank = [tile_vars[tile] for tile in self.scheme.tiles_with(EMPTY_TEXT) if tile in tile_vars]
                    self.solver.count({*lits, *blank}, 1, 1, weight)

    def _area(self, area):
        """area 안의 칸들. 사각형 하나 또는 겹치지 않는 사각형의 목록."""
        if isinstance(area, list):
            return [rc for one in area for rc in self._area(one)]
        r0, c0, r1, c1 = area or (0, 0, self.rows, self.cols)
        check(0 <= r0 < r1 <= self.rows and 0 <= c0 < c1 <= self.cols, '맵을 벗어난 영역: %s' % (area,))
        return [(rr, cc) for rr in range(r0, r1) for cc in range(c0, c1)]

    def _area_vars(self, texts, area):
        tiles = self.scheme.tiles_with(texts)
        return [(rc, tile, self._vars[rc][tile]) for rc in self._area(area) for tile in tiles]

    def add_safe_start(self, distance, area=None):
        """시작에서 distance칸 안(과 그 왼쪽)에는 구멍과 적이 없다. area 안의 타일에만 적용한다."""
        check(self._reach is not None, '이동 규칙이 있어야 시작 안전 구역을 쓸 수 있습니다.')
        starts = self._reach[0]
        enemies, opens = self.scheme.tiles_with(ENEMY_TEXT), self.scheme.tiles_with(OPEN_TEXTS)
        for rr, cc in self._area(area):
            for tile in opens if rr == self.rows - 1 else enemies:
                for (_, start_col), start in starts.items():
                    if cc <= start_col + distance:
                        self.solver.implies_any(self._vars[(rr, cc)][tile], [-start])

    def add_hill(self):
        """계단처럼 땅에서 솟은 곳을 하나 이상 만든다. 바닥에서 HILL 높이에 땅 타일이 있으면 된다."""
        self.add_count(GROUND_TEXT, 1, len(HILL) * self.cols, (self.rows - 1 - max(HILL), 0, self.rows - min(HILL), self.cols))

    def add_wall_limit(self, max_wall, area=None):
        """오른쪽으로 갈 때 앞을 막는 벽을 max_wall칸까지로 한다. 뛰어내리는 쪽(오른쪽 면)은 막지 않는다.

        패턴은 3×3칸만 보므로 벽 전체의 높이를 모른다. 샘플 끝의 높은 계단이 뒤집히면 넘기 어려운 벽이 된다.
        벽이 되는 칸이 모두 area 안일 때만 적용한다. 잠근 구간에 원래 있던 벽은 그대로 두고, 잠근 구간 바로 오른쪽에 새로 생기는 벽은 막는다.
        """
        is_open, cells = self._open_vars(), self._area(area)
        inside = set(cells)
        for rr, cc in cells:
            wall = [(rr + d, cc) for d in range(max_wall + 1)]
            if cc and wall[-1][0] < self.rows - 1 and inside.issuperset(wall):
                left = [is_open[(row, cc - 1)] for row, _ in wall]
                self.solver.implies_any(left[0], [-var for var in left[1:]] + [is_open[rc] for rc in wall])

    def add_gap_width(self, min_width=1, max_width=None, area=None):
        """구멍(맨 아래 줄에서 가로로 이어진 빈 칸) 하나하나의 너비. area가 있으면 거기 걸친 구멍에만 적용한다."""
        _, c0, r1, c1 = area or (0, 0, self.rows, self.cols)
        if r1 < self.rows:
            return
        is_open, rr = self._open_vars(), self.rows - 1
        if max_width is not None:
            for cc in range(max(0, c0 - max_width), min(c1, self.cols - max_width)):
                self.solver.implies_any(is_open[(rr, cc)], [-is_open[(rr, cc + d)] for d in range(1, max_width + 1)])
        for length in range(1, min_width):
            for cc in range(max(0, c0 - length + 1), min(c1, self.cols - length + 1)):
                sides = [is_open[(rr, side)] for side in (cc - 1, cc + length) if 0 <= side < self.cols]
                self.solver.implies_any(is_open[(rr, cc)], [-is_open[(rr, cc + d)] for d in range(1, length)] + sides)

    def add_platforms(self, min_size=1, max_size=None, min_gap=1, area=None):
        """공중에 뜬 플랫폼의 길이와 그 사이 간격. (C++ AddPlatformSizeRules를 고친 것)

        플랫폼은 가로로 이어진 막힌 칸 중 아래가 모두 빈 것이다. 땅에 얹힌 계단과 파이프는 세지 않는다.
        최대 길이는 반드시 지키고, 최소 길이와 최소 간격은 되도록 지킨다.
        area=(행 시작, 열 시작, 행 끝, 열 끝)이면 거기 걸친 곳에만 적용한다.
        """
        self._polish = True
        r0, c0, r1, c1 = area or (0, 0, self.rows, self.cols)
        is_open = self._open_vars()
        strong = 10 if self._quick else 1    # 이전 맵을 유지하는 것보다 사용자가 켠 크기 조건이 먼저다

        def windows(length):
            return range(max(0, c0 - length + 1), min(c1, self.cols - length + 1))

        def floating(rr, columns):
            """columns가 모두 막혀 있고 그 아래가 모두 빈 조건."""
            return [-is_open[(rr, cc)] for cc in columns] + [is_open[(rr + 1, cc)] for cc in columns]

        def forbid(lits, weight):
            self.solver.implies_any(lits[0], [-lit for lit in lits[1:]], weight)

        for rr in range(r0, min(r1, self.rows - 1)):
            if max_size is not None:
                for cc in windows(max_size + 1):
                    forbid(floating(rr, range(cc, cc + max_size + 1)), None)
            for length in range(1, min_size):
                for cc in windows(length):
                    sides = [is_open[(rr, side)] for side in (cc - 1, cc + length) if 0 <= side < self.cols]
                    forbid(floating(rr, range(cc, cc + length)) + sides, WEIGHT_PLATFORM_SIZE * strong)
            for length in range(1, min_gap):
                for cc in windows(length):
                    if cc > 0 and cc + length < self.cols:
                        blank = [is_open[(rr, cc + d)] for d in range(length)]
                        forbid(floating(rr, (cc - 1, cc + length)) + blank, WEIGHT_PLATFORM_GAP * strong)

    def add_platform_reach(self, max_gap, area=None):
        """같은 높이의 이웃한 공중 플랫폼 사이가 max_gap칸보다 넓지 않게 되도록 맞춘다. 쉬운 맵의 발판을 촘촘하게 할 때 쓴다."""
        r0, c0, r1, c1 = area or (0, 0, self.rows, self.cols)
        self._polish = True
        strong = 10 if self._quick else 1
        is_open, solver = self._open_vars(), self.solver
        for rr in range(r0, min(r1, self.rows - 1)):
            floats = []
            for cc in range(self.cols):
                var = solver.make_var()
                solver.implies_any(var, [-is_open[(rr, cc)]])
                solver.implies_any(var, [is_open[(rr + 1, cc)]])
                solver.implies_any(is_open[(rr + 1, cc)], [is_open[(rr, cc)], var])
                floats.append(var)
            later = None    # 이 열부터 오른쪽에 플랫폼이 있는지
            for cc in range(self.cols - 1, -1, -1):
                left = cc - max_gap - 2
                var = solver.make_var()
                for lit in [floats[cc]] + ([later] if later else []):
                    solver.implies_any(lit, [var])
                later = var
                if left >= 0 and left + 1 < c1 and cc > c0:    # left와 cc 사이의 빈 칸이 구역에 걸칠 때만
                    blank = [-is_open[(rr, left + d)] for d in range(1, max_gap + 2)]
                    solver.implies_any(floats[left], blank + [-later], WEIGHT_PLATFORM_GAP * strong)

    # ---- 풀이와 결과

    def solve(self, time_limit=120):
        return self.solver.solve(time_limit, self._partial, self._quick, self._polish)

    def get_level(self):
        level = [[None] * self.cols for _ in range(self.rows)]
        for (rr, cc), tile_vars in self._vars.items():
            level[rr][cc] = self.scheme.tile_to_text[self._tile_at(tile_vars)]
        return level

    def _tile_at(self, tile_vars):
        found = [tile for tile, var in tile_vars.items() if self.solver.is_true(var)]
        check(len(found) == 1, '한 칸에 타일이 하나가 아님')
        return found[0]

    def get_path(self):
        """시작에서 끝까지 가장 적은 이동으로 가는 칸의 (행, 열) 목록.

        솔버가 찾은 경로는 빙빙 돌 때가 많아서, 완성된 맵에서 다시 찾는다.
        """
        if self._reach is None:
            return None
        starts, goals, open_tiles, out_edges = self._reach
        tiles = {rc: self._tile_at(tile_vars) for rc, tile_vars in self._vars.items()}
        is_open = {rc: tile in open_tiles for rc, tile in tiles.items()}
        begin = next(rc for rc, var in starts.items() if self.solver.is_true(var))
        end = next(rc for rc, var in goals.items() if self.solver.is_true(var))
        came_from = {begin: None}
        queue = deque([begin])
        while queue:
            node = queue.popleft()
            if node == end:
                path = []
                while node is not None:
                    path.append(node)
                    node = came_from[node]
                return path[::-1]
            for _, dest, need_open, need_closed in out_edges[node]:
                if (dest not in came_from and is_open[dest] and all(is_open[rc] for rc in need_open)
                        and not any(is_open[rc] for rc in need_closed)):
                    came_from[dest] = node
                    queue.append(dest)
        raise RuntimeError('완성된 맵에서 경로를 찾지 못함')
