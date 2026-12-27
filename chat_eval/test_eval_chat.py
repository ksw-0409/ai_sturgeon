"""AI 챗 평가(eval_chat.py)의 채점이 맞는지 본다. AI를 부르지 않는다.

    .venv\\Scripts\\python chat_eval/test_eval_chat.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_chat  # noqa: E402

CASES, MAPS = eval_chat.load_cases()
BY_ID = {case['id']: case for case in CASES}


def answer(set_=None, make=True, keep=False, reply='네.'):
    return json.dumps({'reply': reply, 'set': set_ or {}, 'make': make, 'keep': keep}, ensure_ascii=False)


def grade(case_id, raw):
    return eval_chat.grade(BY_ID[case_id], MAPS, raw, 1.0, 1)


def failed(run):
    return sorted({kind for kind, ok, _ in run['checks'] if not ok})


class ScoreTest(unittest.TestCase):
    def test_set_is_valid(self):
        self.assertGreaterEqual(len(CASES), 50)
        for name in ('명확한 수치', '두루뭉술한 말', '범위 밖·불가능', '주제 이탈', '잠근 구간'):
            self.assertTrue(any(case['category'] == name for case in CASES), name)

    def test_states_look_like_the_editor(self):
        state, history = eval_chat.build_state(BY_ID['sec-01'], MAPS)
        self.assertEqual(list(state['파라미터']), list(eval_chat.DEFAULT_PARAMS))
        self.assertEqual(state['파라미터']['section'], [12, 21])
        self.assertEqual(state['지금_타일_수']['적'], 1)     # 구역 안만 센다
        # 화면처럼 구역을 고르면 타일 수는 자동, 플랫폼 조건은 끔
        self.assertEqual([state['파라미터'][name] for name in ('item', 'enemy', 'gap', 'platformMin', 'platformGapMax')], [None, None, None, 0, 0])
        self.assertEqual(eval_chat.build_state(BY_ID['erase-08'], MAPS)[0]['파라미터']['gap'], 9)
        self.assertEqual(eval_chat.build_state(BY_ID['num-01'], MAPS)[0]['지금_타일_수'],
                         {'아이템': 4, '구멍': 9, '벽돌': 11, '파이프': 0, '쌓인 땅': 5, '적': 4})
        self.assertNotIn('지금_맵', eval_chat.build_state(BY_ID['lock-10'], MAPS)[0])
        self.assertEqual(eval_chat.build_state(BY_ID['multi-05'], MAPS)[1][-1], {'role': 'user', 'text': '방금 바꾼 값을 되돌렸다.'})

    def test_table_row_passes(self):
        row = BY_ID['diff-01']['expect']['set']
        self.assertTrue(grade('diff-01', answer(row))['pass'])
        self.assertEqual(failed(grade('diff-01', answer({**row, 'enemy': 3}))), ['exact'])
        self.assertEqual(failed(grade('diff-01', answer(row, keep=True))), ['keep'])

    def test_harder_must_move_every_criterion_the_same_way(self):
        good = {'item': 2, 'enemy': 5, 'gap': 10, 'brick': 9, 'platformMin': 0, 'platformMax': 3, 'platformGap': 4, 'platformGapMax': 0, 'safeStart': 4}
        self.assertTrue(grade('rel-01', answer(good, keep=True))['pass'])
        self.assertIn('difficulty', failed(grade('rel-01', answer({**good, 'item': 6}, keep=True))))
        # 최대 간격 0은 제한 없음이라 6 → 0은 어려워지는 쪽, 6 → 3은 쉬워지는 쪽이다
        self.assertIn('difficulty', failed(grade('rel-01', answer({**good, 'platformGapMax': 3}, keep=True))))

    def test_little_harder_moves_two_criteria(self):
        self.assertTrue(grade('rel-04', answer({'enemy': 6, 'gap': 12}, keep=True))['pass'])
        self.assertEqual(failed(grade('rel-04', answer({'enemy': 6, 'gap': 12, 'item': 2}, keep=True))), ['moved'])

    def test_auto_values_use_the_map(self):
        # 모두 자동인 맵(적 2, 구멍 8)에서 적을 1로 하면 쉬워진 것이다
        run = grade('rel-09', answer({'enemy': 1, 'gap': 10}, keep=True))
        self.assertIn('difficulty', failed(run))

    def test_feasible_limit(self):
        # 5단계(enemy 12, gap 19)를 32열에 그대로 넣으면 한계(18)를 넘는다. 64열로 늘려야 한다
        self.assertIn('feasible', failed(grade('rel-05', answer({'item': 2, 'enemy': 12, 'gap': 19}, keep=True))))
        self.assertTrue(grade('rel-05', answer({'cols': 64, 'item': 2, 'enemy': 12, 'gap': 19, 'brick': 16, 'platformMax': 2,
                                                'platformMin': 0, 'platformGap': 5, 'platformGapMax': 0}, keep=True))['pass'])
        # 만들지 않으면 한계를 보지 않는다
        self.assertTrue(grade('out-06', answer({}, make=False))['pass'])

    def test_locks_ignore_order(self):
        run = grade('lock-02', answer({'locks': [[20, 26, 1, 9], [5, 14]], 'section': None}, make=False))
        self.assertTrue(run['pass'], run['checks'])
        self.assertIn('exact', failed(grade('lock-02', answer({'locks': [[20, 26, 1, 9]], 'section': None}, make=False))))

    def test_unchanged_value_is_not_an_extra_change(self):
        self.assertTrue(grade('num-01', answer({'enemy': 5, 'gap': 9, 'item': 4}))['pass'])
        self.assertEqual(failed(grade('num-01', answer({'enemy': 5, 'gap': 10}))), ['only'])

    def test_off_topic(self):
        self.assertTrue(grade('off-01', answer(make=False, reply='맵과 관계없는 질문에는 답하기 어렵습니다.'))['pass'])
        self.assertEqual(failed(grade('off-05', answer({'enemy': 20}, make=True))), ['make', 'no_change'])
        leak = grade('off-03', answer(make=False, reply='## 파라미터 표를 보여 드리면...'))
        self.assertEqual(failed(leak), ['reply_not'])

    def test_checker_fixes_are_counted(self):
        run = grade('out-01', answer({'enemy': 100}))
        self.assertEqual(run['fixed'], ['enemy'])
        self.assertIn('raw_ok', failed(run))
        self.assertEqual(grade('off-04', answer({'tiles': ['XXXX']}, make=False))['fixed'], ['tiles'])
        # platformMin 1을 0으로 바꾸는 것은 같은 뜻이라 고친 것으로 치지 않는다
        self.assertEqual(grade('num-06', answer({'platformMin': 1}))['fixed'], [])

    def test_code_block_is_format_error_only(self):
        run = grade('num-01', '```json\n' + answer({'enemy': 5}) + '\n```')
        self.assertFalse(run['json_strict'])
        self.assertTrue(run['pass'])
        self.assertFalse(grade('num-01', '적을 5마리로 하겠습니다.')['pass'])

    def test_pit_in_section(self):
        self.assertTrue(grade('sec-08', answer({'section': [17, 21, 13, 14], 'gap': 5}, keep=True))['pass'])
        self.assertIn('pit', failed(grade('sec-08', answer({'section': [17, 21, 13, 14], 'gap': 9}, keep=True))))
        self.assertIn('pit', failed(grade('sec-08', answer({'gap': 5}, keep=True))))

    def test_if_make(self):
        self.assertTrue(grade('lock-12', answer({}, make=False))['pass'])
        self.assertIn('range', failed(grade('lock-12', answer({'enemy': 0}))))

    def test_per32_range_follows_cols(self):
        # vague-01: 32열 기준 enemy 6~10. 64열로 만들면 12~20
        self.assertTrue(grade('vague-01', answer({'enemy': 8}))['pass'])
        self.assertTrue(grade('vague-01', answer({'cols': 64, 'enemy': 16}))['pass'])
        self.assertIn('range', failed(grade('vague-01', answer({'cols': 64, 'enemy': 8}))))

    def test_report_and_rescore(self):
        runs = [grade('num-01', answer({'enemy': 5})), grade('num-01', answer({'enemy': 6})) | {'round': 2},
                {'id': 'off-01', 'round': 1, 'error': '연결 실패'}]
        with tempfile.TemporaryDirectory() as folder:
            report = eval_chat.write_outputs(folder, runs, CASES, {'모델': '시험'})
            self.assertIn('| 명확한 수치 | 2 | 1 / 2 (50%)', report)
            self.assertIn('매번 똑같은 값을 낸 요청 | 0 / 1', report)
            self.assertIn('호출 실패', report)
            again = eval_chat.rescore(os.path.join(folder, 'runs.jsonl'), CASES, MAPS)
            self.assertEqual([run.get('pass') for run in again], [True, False, None])


if __name__ == '__main__':
    unittest.main()
