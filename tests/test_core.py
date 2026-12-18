"""실행: python tests/test_core.py"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import ai  # noqa: E402
import app  # noqa: E402
from generate import Painter, generate, platform_problems  # noqa: E402
from sturgeon_core.common import read_level  # noqa: E402
from sturgeon_core.learn import learn  # noqa: E402
from sturgeon_core.moves import platform_moves  # noqa: E402

AIR_ROWS = [''.join(row) for row in read_level(os.path.join(ROOT, 'samples', 'mario-1-1-clean.lvl'))]    # 벽돌 위와 허공에도 적이 있는 맵
ENEMY_ROWS = [row if rr == 12 else row.replace('E', '-') for rr, row in enumerate(AIR_ROWS)]    # 적이 땅 위에만 있는 맵
PLAIN_ROWS = [row.replace('E', '-') for row in ENEMY_ROWS]
PLAIN_ROWS[8] = PLAIN_ROWS[8].replace('S', '-')    # 숨은 블록도 뺀 맵
SAMPLE = learn([PLAIN_ROWS])


def make_map(req):
    return app.make_map({'sample': {'texts': ENEMY_ROWS}, **req})


class CoreTest(unittest.TestCase):
    def check_path(self, result):
        """솔버의 답을 믿지 않고 경로의 모든 이동을 다시 확인한다."""
        tiles, path = result['tiles'], result['path']
        is_open = lambda rr, cc: tiles[rr][cc] in '-{}'
        self.assertEqual(tiles[path[0][0]][path[0][1]], '{')
        self.assertEqual(tiles[path[-1][0]][path[-1][1]], '}')
        for (fr, fc), (tr, tc) in zip(path, path[1:]):
            ok = any((fr + dr, fc + dc) == (tr, tc) and is_open(tr, tc)
                     and all(is_open(fr + r, fc + c) for r, c in need_open)
                     and all(not is_open(fr + r, fc + c) for r, c in need_closed)
                     for (dr, dc), need_open, need_closed in platform_moves())
            self.assertTrue(ok, '갈 수 없는 이동: %s -> %s' % ((fr, fc), (tr, tc)))

    def test_basic(self):
        result = generate(SAMPLE, 14, 24, seed=1)
        self.assertEqual((len(result['tiles']), len(result['tiles'][0])), (14, 24))
        self.check_path(result)

    def test_same_seed_same_map(self):
        self.assertEqual(generate(SAMPLE, 14, 20, seed=3), generate(SAMPLE, 14, 20, seed=3))

    def test_counts(self):
        result = generate(SAMPLE, 14, 32, seed=2, counts=[('Q', 6, 8, None), ('-', 5, 8, (13, 16, 14, 32))])
        self.assertTrue(6 <= ''.join(result['tiles']).count('Q') <= 8)
        self.assertTrue(5 <= result['tiles'][13][16:].count('-') <= 8)
        self.check_path(result)

    def test_heights(self):
        tiles = generate(SAMPLE, 14, 32, seed=2, keep_heights=True)['tiles']
        self.assertLessEqual({rr for rr, row in enumerate(tiles) if 'S' in row or 'Q' in row}, {5, 9})

    def test_safe_start(self):
        # 적이 많은 샘플: 기본 샘플의 평평한 땅 위에 적을 놓는다
        texts = [list(row) for row in PLAIN_ROWS]
        for cc in range(72, 130, 4):
            if all(texts[12][cc + d] == '-' and texts[13][cc + d] == 'X' for d in (-1, 0, 1)):
                texts[12][cc] = 'E'
        scheme = learn([texts])
        for seed in (1, 2, 3):
            result = generate(scheme, 14, 32, seed=seed, safe_start=8, counts=[('E', 4, 6, None), ('-', 6, 9, (13, 0, 14, 32))])
            end = result['path'][0][1] + 8
            self.assertNotIn('-', result['tiles'][13][:end + 1])
            self.assertNotIn('E', ''.join(row[:end + 1] for row in result['tiles']))
            self.assertGreaterEqual(''.join(result['tiles']).count('E'), 4)

    def test_platforms(self):
        tiles = ['-X--XXX-',    # 1칸 플랫폼(짧음), 간격 2(좁음), 3칸 플랫폼(긺)
                 '--------',
                 '-{X-X---',    # 4열은 계단 위라서 세지 않고, 2열만 짧은 플랫폼
                 '----XX--',
                 'XXXXXXXX']
        self.assertEqual(platform_problems(tiles, 2, 2, 3), (3, 1))
        stairs = 0
        for seed in (1, 2, 3):
            result = generate(SAMPLE, 14, 32, seed=seed, platform=(3, 6, 3))
            self.assertEqual(platform_problems(result['tiles'], 1, 6, 1), (0, 0))    # 최대 크기는 반드시
            self.assertLessEqual(sum(platform_problems(result['tiles'], 3, 6, 3)), 1)
            stairs += ''.join(result['tiles'][:-1]).count('X')
        self.assertGreater(stairs, 10)    # 최소 크기를 켜도 계단이 나온다

    def test_gap_width(self):
        """구멍 하나하나의 너비와 정확한 개수. 적은 땅 위에만 있어야 한다."""
        sample = learn([ENEMY_ROWS])
        for seed, (low, high) in enumerate([(1, 2), (4, 6), (5, None)], 1):
            tiles = generate(sample, 14, 32, seed=seed, counts=[('-', 8, 8, (13, 0, 14, 32)), ('E', 4, 4, None)],
                             gap_width=(low, high), keep_heights=True)['tiles']
            widths = [len(run) for run in tiles[13].split('X') if run]
            self.assertEqual(sum(widths), 8)
            self.assertTrue(all(low <= width <= (high or 99) for width in widths), widths)
            self.assertEqual((tiles[12].count('E'), ''.join(tiles).count('E')), (4, 4))

    def test_section(self):
        """고른 직사각형만 바뀌어야 한다. 경계가 걸렸으면 둘레 4칸 안에서만 더 바뀐다."""
        base = {'cols': 32, 'seed': 1, 'keepHeight': True, 'safeStart': 5}
        tiles = make_map(base)['tiles']
        for area, counts in (((0, 10, 14, 22), {'enemy': 2, 'gap': 3}),    # 위아래 전체
                             ((4, 8, 7, 20), {'item': 3}),                  # 공중만
                             ((6, 8, 8, 20), {'brick': 4}),                 # 샘플에 벽돌이 없는 높이
                             ((9, 12, 14, 24), {'gap': 4})):                # 땅 쪽만
            result = make_map({**base, 'area': area, 'tiles': tiles, 'counts': counts})
            new = result['tiles']
            r0, c0, r1, c1 = area
            outside = 0
            for rr, (before, after) in enumerate(zip(tiles, new)):
                for cc, pair in enumerate(zip(before, after)):
                    if pair[0] != pair[1] and not app.is_inside(area, rr, cc):
                        outside += 1
                        self.assertTrue(app.is_inside((r0 - 4, c0 - 4, r1 + 4, c1 + 4), rr, cc))
            self.assertEqual(outside, result['outside'])
            inside = [row[c0:c1] for row in new[r0:r1]]
            for name, value in counts.items():
                found = inside[-1].count('-') if name == 'gap' else sum(row.count(text) for row in inside for text in app.CONTROLS[name])
                self.assertTrue(value <= found <= value + 2, (area, name, found))
            self.assertEqual(result['freeHeights'], area[0] == 6)
        with self.assertRaises(RuntimeError):    # 맨 아래 줄이 없는 구역에는 구멍을 낼 수 없다
            make_map({**base, 'area': [2, 8, 9, 20], 'tiles': tiles, 'counts': {'gap': 3}})
        self.assertIn('절반', app.why_impossible({'cols': 32, 'counts': {'gap': 12, 'enemy': 8}}))

    def test_keep(self):
        """한 단계 어렵게 해도 이전 맵이 대부분 남고, 요청한 수는 정확해야 한다."""
        base = {'cols': 32, 'seed': 1, 'keepHeight': True, 'safeStart': 5}
        tiles = make_map({**base, 'counts': {'gap': 3, 'enemy': 2}})['tiles']
        harder = {**base, 'counts': {'gap': 6, 'enemy': 4}, 'tiles': tiles}
        new, fresh = (make_map({**harder, 'keep': keep})['tiles'] for keep in (True, False))
        self.assertEqual((new[13].count('-'), ''.join(new).count('E')), (6, 4))
        kept, remade = (sum(a != b for pair in zip(tiles, other) for a, b in zip(*pair)) for other in (new, fresh))
        self.assertLess(kept, remade / 2)
        longer = make_map({**base, 'cols': 40, 'tiles': tiles, 'keep': True})
        self.assertEqual(len(longer['tiles'][0]), 40)

    def test_erase(self):
        """고른 구역에서 말한 것만 지워야 한다. 지운 자리에 다른 블록이 생기면 안 된다."""
        base = {'cols': 32, 'seed': 1, 'keepHeight': True, 'safeStart': 0, 'keep': True}
        tiles = [list('-' * 32) for _ in range(12)] + [list('--{' + '-' * 26 + 'X--'), list('X' * 32)]
        tiles[11][29] = '}'
        for rr, cc, text in [(9, 12, 'S'), (9, 13, 'Q'), (9, 14, 'S'), (12, 10, 'E')] + [(12 - h, c, 'X') for c in range(17, 21) for h in range(c - 16)]:
            tiles[rr][cc] = text
        base['tiles'] = tiles = [''.join(row) for row in tiles]
        inside = lambda area, rows: ''.join(row[area[1]:area[3]] for row in rows[area[0]:area[2]])
        for area, counts, gone in (((8, 11, 11, 16), {'brick': 0}, 'S'), ((11, 8, 13, 13), {'enemy': 0}, 'E'), ((8, 16, 13, 22), {'block': 0}, 'X'),
                                   ((8, 11, 14, 16), {'item': 0, 'brick': 0, 'block': 0, 'gap': 5}, 'SQX')):
            new = make_map({**base, 'area': area, 'counts': counts})['tiles']
            self.assertFalse(set(gone) & set(inside(area, new)), (counts, new))
            for text in 'SQE':
                self.assertLessEqual(inside(area, new).count(text), inside(area, tiles).count(text))
            for rr, (before, after) in enumerate(zip(tiles, new)):
                self.assertTrue(all(a == b or app.is_inside(area, rr, cc) for cc, (a, b) in enumerate(zip(before, after))))
        # 바닥을 지운(샘플에 없는 모양이 남은) 맵도 다른 곳을 이어서 고칠 수 있어야 한다
        more = make_map({**base, 'tiles': new, 'area': (9, 20, 14, 28), 'counts': {'enemy': 1}})
        self.assertEqual(more['tiles'][13][11:16], '-----')
        self.assertIn('깃발', app.why_impossible({**base, 'area': (12, 26, 14, 32), 'counts': {'gap': 6}}))

    def test_air_enemies(self):
        """공중에도 적이 있는 샘플이면 땅이 모자란 조건도 풀리고, 다른 것을 지울 때 떠 있는 적은 남아야 한다."""
        base = {'cols': 32, 'seed': 1, 'keepHeight': True, 'safeStart': 2}
        hard = {**base, 'counts': {'gap': 8, 'enemy': 10}}
        self.assertIsNone(make_map(hard))
        tiles = make_map({**hard, 'sample': {'texts': AIR_ROWS}})['tiles']
        self.assertEqual(''.join(tiles).count('E'), 10)
        flying = [(rr, cc) for rr in range(13) for cc in range(32) if tiles[rr][cc] == 'E' and tiles[rr + 1][cc] in '-E']
        self.assertTrue(flying)
        erased = app.erase(tiles, (0, 0, 12, 32), {'item': 0})
        self.assertTrue(all(erased[rr][cc] == 'E' for rr, cc in flying))

    def test_platforms_when_editing(self):
        """짧은 플랫폼이 있는 맵을 고치면서 최소 크기를 켜면, 짧은 것이 없어지고 나머지는 남아야 한다."""
        base = {'cols': 32, 'keepHeight': True, 'safeStart': 5}
        before = after = 0
        for seed in (1, 2, 3):
            tiles = make_map({**base, 'seed': seed, 'counts': {'brick': 12}})['tiles']
            new = make_map({**base, 'seed': seed, 'platform': {'min': 3}, 'tiles': tiles, 'keep': True})['tiles']
            before += platform_problems(tiles, 3)[0]
            after += platform_problems(new, 3)[0]
            self.assertLess(sum(a != b for pair in zip(tiles, new) for a, b in zip(*pair)), 30)
        self.assertGreater(before, 5)
        self.assertLessEqual(after, 1)

    def test_difficulty(self):
        """쉬움, 보통, 어려움으로 갈수록 발판은 작아지고 간격은 넓어지고 구멍은 넓어져야 한다. 값은 ai_prompt.md의 2, 3, 4단계다."""
        steps = [({'item': 6, 'enemy': 2, 'gap': 4, 'brick': 14}, {'min': 3, 'max': 6, 'far': 4}),
                 ({'item': 4, 'enemy': 4, 'gap': 9, 'brick': 11}, {'min': 2, 'max': 4, 'gap': 2, 'far': 6}),
                 ({'item': 2, 'enemy': 6, 'gap': 12, 'brick': 9}, {'max': 3, 'gap': 4})]
        sizes, spaces = [], []
        for counts, platform in steps:
            size, space = [], []
            for seed in (1, 2, 3):
                tiles = make_map({'sample': {'texts': AIR_ROWS}, 'cols': 36 if counts['gap'] == 12 else 32, 'seed': seed, 'keepHeight': True, 'safeStart': 4,
                                  'counts': counts, 'platform': platform})['tiles']
                self.assertEqual(tiles[13].count('-'), counts['gap'])
                low, high = app.pit_widths(counts['gap'])
                self.assertTrue(all(max(2, low) <= len(pit) <= high for pit in re.findall('-+', tiles[13])), tiles[13])
                for text, name in (('Q', 'item'), ('E', 'enemy'), ('S', 'brick')):
                    self.assertEqual(''.join(tiles).count(text), counts[name])
                for row, below in zip(tiles, tiles[1:]):
                    last = None
                    for found in re.finditer(r'[^-Eo{}]+', row):
                        if not below[found.start():found.end()].strip('-Eo{}'):
                            size.append(len(found.group()))
                            if last is not None:
                                space.append(found.start() - last)
                            last = found.end()
                        else:
                            last = None
            sizes.append(sum(size) / len(size))
            spaces.append(sum(space) / max(1, len(space)))
        self.assertTrue(sizes[0] > sizes[1] > sizes[2], sizes)
        self.assertTrue(spaces[0] < spaces[1] < spaces[2], spaces)

    def test_varied(self):
        """새 맵은 어려워도 계단이나 파이프가 있고, 자동 타일의 개수가 맵마다 달라야 한다."""
        counts = set()
        for seed in (1, 2, 3):
            tiles = make_map({'cols': 32, 'seed': seed, 'keepHeight': True, 'safeStart': 4,
                                  'counts': {'gap': 8, 'enemy': 5}})['tiles']
            self.assertTrue('<' in ''.join(tiles) or 'X' in ''.join(tiles[9:12]))
            counts.add((''.join(tiles).count('Q'), ''.join(tiles).count('S')))
        self.assertGreater(len(counts), 1)

    def test_max_step(self):
        path = generate(SAMPLE, 14, 32, seed=1, max_step=2)['path']
        for (fr, _), (tr, _) in zip(path, path[1:]):
            self.assertTrue(abs(fr - tr) <= 2 or max(fr, tr) >= 10)

    def test_ai_answer(self):
        answer = ai.parse('```json\n{"reply": "네", "make": true, "set": {"gap": 99, "platformMin": 1, "enemy": null, '
                          '"section": [3, 9, 4, 6], "cols": "x", "delete": 1}}\n```')
        self.assertEqual(answer, {'reply': '네', 'make': True, 'keep': False,
                                  'set': {'gap': 24, 'platformMin': 0, 'enemy': None, 'section': [3, 9, 4, 6]}})
        self.assertEqual(ai.parse('그냥 말'), {'reply': '그냥 말', 'set': {}, 'make': False, 'keep': False})

    def test_impossible(self):
        self.assertIsNone(generate(SAMPLE, 14, 16, counts=[('-', 16, 16, (13, 0, 14, 16))]))

    def test_basic_sample(self):
        """편집기가 켜질 때 쓰는 이미지와 lvl이 서로 맞고, 블록에 빈 칸 그림을 쓰지 않아야 한다."""
        found = app.basic_sample()
        self.assertNotIn('error', found)
        result = app.make_map({'sample': found, 'cols': 24, 'seed': 1, 'keepHeight': True})
        sky = {found['grid'][rr][cc] for rr, row in enumerate(found['texts']) for cc, text in enumerate(row) if text == '-'}
        for row, image_row in zip(result['tiles'], result['images']):
            for text, image in zip(row, image_row):
                self.assertEqual(text in '-{}', image in sky)
        with self.assertRaises(RuntimeError):
            app.make_map({'cols': 24, 'seed': 1})

    def test_paint(self):
        """시작·끝 타일이 없는 샘플로 만들고, 글자에 맞는 그림만 입혀야 한다."""
        texts = ['------------', '----Q-------', '------------', '------------', 'XXXXX--XXXXX']
        images = [[ord(text) for text in row] for row in texts]
        images[0][3] = 999    # 빈 칸이지만 그림이 다른 타일 (구름)
        texts[0] = '--------Q---'    # 이미지에는 안 보이는 숨은 블록
        result = generate(learn([texts]), 5, 12, seed=1)
        for row, image_row in zip(result['tiles'], Painter(texts, images).paint(result['tiles'])):
            for text, image in zip(row, image_row):
                self.assertTrue(image == ord(text) or (text, image) == ('-', 999))
        self.assertEqual(result['tiles'][result['path'][0][0] + 1][result['path'][0][1]], 'X')


if __name__ == '__main__':
    unittest.main()
