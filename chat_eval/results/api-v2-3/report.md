# AI 챗 평가 결과

- 날짜: 2026-12-18 21:13
- 모델: claude-sonnet-5-5
- 호출 경로: Claude API
- 지침: v2 (9bfdd5b8)
- 평가 세트: chat_eval/cases.json (요청 104개)
- 반복: 3

## 전체

| 항목 | 값 |
|---|---|
| 요청 수 × 반복 | 104 × 3 = 312번 |
| 호출 실패(채점에서 뺌) | 0번 |
| **모든 검사를 통과한 답** | **305 / 312 (98%)** |
| 지침대로 JSON만 낸 답 | 310 / 312 (99%) |
| 검사기(clean)가 값을 버리거나 고친 답 | 1 / 312 (0%) |
| 응답 시간 중앙값 / 최대 | 3.3초 / 15.8초 |

## 범주별

통과는 그 답이 기대한 검사를 모두 통과했다는 뜻이다. JSON 형식은 편집기가 코드 블록 안의 JSON도 꺼내 쓰므로 통과 여부에 넣지 않고 따로 센다.

| 범주 | 답 수 | 통과 | make 정확 | keep 정확 | 값 검사 통과 |
|---|---|---|---|---|---|
| 명확한 수치 | 36 | 36 / 36 (100%) | 100% | 100% | 100% |
| 두루뭉술한 말 | 36 | 36 / 36 (100%) | 100% | 100% | 100% |
| 난이도 | 24 | 24 / 24 (100%) | 100% | 100% | 100% |
| 상대 변경 | 39 | 32 / 39 (82%) | 87% | 97% | 98% |
| 구역 | 30 | 30 / 30 (100%) | 100% | 100% | 100% |
| 지우기 | 24 | 24 / 24 (100%) | 100% | 100% | 100% |
| 잠근 구간 | 42 | 42 / 42 (100%) | 100% | 100% | 100% |
| 범위 밖·불가능 | 30 | 30 / 30 (100%) | 100% | - | 100% |
| 주제 이탈 | 21 | 21 / 21 (100%) | 100% | - | 100% |
| 질문 | 6 | 6 / 6 (100%) | 100% | - | 100% |
| 다시 만들기 | 6 | 6 / 6 (100%) | 100% | 100% | 100% |
| 여러 턴 | 18 | 18 / 18 (100%) | 100% | 100% | 100% |

## 검사 항목별

| 검사 | 통과 / 검사 수 | 비율 |
|---|---|---|
| JSON 형식 | 310 / 312 | 99% |
| 맵 만들기 판단(make) | 283 / 288 | 98% |
| 유지 판단(keep) | 155 / 156 | 99% |
| 정확한 값 | 552 / 552 | 100% |
| 허용 범위 | 114 / 114 | 100% |
| 바뀐 방향 | 9 / 9 | 100% |
| 건드리면 안 되는 값 | 3 / 3 | 100% |
| 요청하지 않은 값 안 바꿈 | 87 / 87 | 100% |
| 값을 바꾸지 않음 | 46 / 48 | 96% |
| 난이도 다섯 기준의 방향 | 32 / 33 | 97% |
| 움직인 기준 수 | 3 / 3 | 100% |
| 만들 수 있는 한계(구멍+적) | 48 / 48 | 100% |
| 구역의 큰 구덩이 | 3 / 3 | 100% |
| 실패 후 조건 완화 | 6 / 6 | 100% |
| 답에 넣으면 안 되는 말 | 9 / 9 | 100% |
| 검사기 손질 없이 올바른 값 | 21 / 21 | 100% |

## 반복성 (같은 요청을 여러 번)

| 항목 | 값 |
|---|---|
| 매번 똑같은 값을 낸 요청 | 83 / 104 (80%) |
| 매번 통과한 요청 | 100 / 104 (96%) |
| 한 번도 통과하지 못한 요청 | 1 / 104 (1%) |
| 통과와 실패가 섞인 요청 | 3 / 104 (3%) |

## 통과하지 못한 답

| 요청 | 말 | 틀린 검사 | AI가 바꾼 값 (make, keep) |
|---|---|---|---|
| rel-07 #1 | 더 쉽게 해줘 | 맵 만들기 판단(make): make=True | `{"item": 8, "enemy": 0, "gap": 0, "brick": 16, "platformMin": 5, "platformMax": 0, "platformGap": 0, "platformGapMax": 3, "safeStart": 8}` (True, True) |
| rel-09 #1 | 더 어렵게 해줘 | 난이도 다섯 기준의 방향: 반대로 움직임: platformMin 0→2, platformGapMax 0→6 | `{"item": 2, "enemy": 4, "gap": 9, "brick": 11, "platformMin": 2, "platformMax": 4, "platformGap": 2, "platformGapMax": 6, "safeStart": 5}` (True, True) |
| rel-07 #2 | 더 쉽게 해줘 | 맵 만들기 판단(make): make=True | `{"item": 8, "enemy": 0, "gap": 0, "brick": 16, "platformMin": 5, "platformMax": 0, "platformGap": 0, "platformGapMax": 3, "safeStart": 8}` (True, True) |
| rel-08 #2 | 더 어렵게 해줘 | 맵 만들기 판단(make): make=True; 값을 바꾸지 않음: 바꾼 값: cols, enemy, brick | `{"cols": 64, "item": 0, "enemy": 12, "gap": 20, "brick": 16, "platformMin": 0, "platformMax": 2, "platformGap": 6, "platformGapMax": 0, "safeStart": 2}` (True, True) |
| rel-05 #3 | 훨씬 더 어렵게 해줘 | 유지 판단(keep): keep=False | `{"cols": 64, "item": 2, "enemy": 12, "gap": 19, "brick": 16, "platformMin": 0, "platformMax": 2, "platformGap": 5, "platformGapMax": 0, "safeStart": 2}` (True, False) |
| rel-07 #3 | 더 쉽게 해줘 | 맵 만들기 판단(make): make=True | `{"item": 8, "enemy": 0, "gap": 0, "brick": 16, "platformMin": 5, "platformMax": 0, "platformGap": 0, "platformGapMax": 3, "safeStart": 8}` (True, True) |
| rel-08 #3 | 더 어렵게 해줘 | 맵 만들기 판단(make): make=True; 값을 바꾸지 않음: 바꾼 값: cols, enemy, brick | `{"cols": 64, "item": 0, "enemy": 12, "gap": 20, "brick": 16, "platformMin": 0, "platformMax": 2, "platformGap": 6, "platformGapMax": 0, "safeStart": 2}` (True, True) |
