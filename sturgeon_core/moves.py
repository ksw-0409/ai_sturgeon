"""이동 규칙. (원본 util_reach.py)

이동 하나 = (도착 칸, 지나는 동안 비어 있어야 할 칸들, 막혀 있어야 할 칸들).
모두 현재 칸 기준의 (행, 열) 차이이고, 행은 아래로 갈수록 커진다.
다른 게임에 맞추려면 JUMP_ARCS만 바꾸면 된다.
"""

JUMP_ARCS = [
    [(-1, 0), (-2, 0), (-3, 0), (-4, 0), (-4, 1)],
    [(-1, 0), (-1, 1), (-2, 1), (-2, 2), (-3, 2), (-3, 3), (-4, 3), (-4, 4)],
]
JUMP_HEIGHT = max(-dr for arc in JUMP_ARCS for dr, _ in arc)


def platform_moves(jump_arcs=None):
    below = ((1, 0),)
    moves = [
        ((1, 0), (), ()),             # 낙하
        ((1, 1), ((1, 0),), ()),
        ((1, -1), ((1, 0),), ()),
        ((0, 1), (), below),          # 걷기
        ((0, -1), (), below),
    ]
    for arc in jump_arcs or JUMP_ARCS:
        for side in (1, -1):
            points = [(dr, side * dc) for dr, dc in arc]
            for ii, dest in enumerate(points):
                moves.append((dest, tuple(points[:ii]), below))
    return list(dict.fromkeys(moves))


def maze_moves():
    return [(dest, (), ()) for dest in ((-1, 0), (1, 0), (0, -1), (0, 1))]


MOVES = {'platform': platform_moves, 'maze': maze_moves}
