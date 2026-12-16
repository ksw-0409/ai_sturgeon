"""실행: python tests/test_core.py"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from generate import Painter, generate, load_scheme  # noqa: E402
from sturgeon_core.common import read_level  # noqa: E402
from sturgeon_core.learn import learn  # noqa: E402
from sturgeon_core.moves import platform_moves  # noqa: E402

SAMPLE = load_scheme([os.path.join(ROOT, 'samples', 'mario-1-1-generic.lvl')])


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
        texts = [list(row) for row in read_level(os.path.join(ROOT, 'samples', 'mario-1-1-generic.lvl'))]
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

    def test_impossible(self):
        self.assertIsNone(generate(SAMPLE, 14, 16, counts=[('-', 16, 16, (13, 0, 14, 16))]))

    def test_paint(self):
        """시작·끝 타일이 없는 샘플로 만들고, 글자에 맞는 그림만 입혀야 한다."""
        texts = ['------------', '----Q-------', '------------', '------------', 'XXXXX--XXXXX']
        images = [[ord(text) for text in row] for row in texts]
        images[0][3] = 999    # 빈 칸이지만 그림이 다른 타일 (구름)
        result = generate(learn([texts]), 5, 12, seed=1)
        for row, image_row in zip(result['tiles'], Painter(texts, images).paint(result['tiles'])):
            for text, image in zip(row, image_row):
                self.assertTrue(image == ord(text) or (text, image) == ('-', 999))
        self.assertEqual(result['tiles'][result['path'][0][0] + 1][result['path'][0][1]], 'X')


if __name__ == '__main__':
    unittest.main()
