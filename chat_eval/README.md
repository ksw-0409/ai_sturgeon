# AI 챗 평가

실제 Claude가 기획자의 말을 `ai_prompt.md`대로 파라미터로 바꾸는지 채점한다. 편집기와 같은 `ai.py`(`ask` → `parse` → `clean`)를 쓰고, `ai.py`는 고치지 않는다.

| 파일 | 내용 |
|---|---|
| `eval_chat.py` | 요청을 보내고 채점해 보고서를 쓴다 |
| `cases.json` | 평가 세트. 요청, 상태, 기대값, 근거(`note`). 쓰는 법은 파일 맨 위 `_설명` |
| `maps.json` | 상태에 넣는 "지금 맵". 엔진으로 실제로 만든 맵과 그때의 파라미터 |
| `test_eval_chat.py` | 채점기 테스트. AI를 부르지 않는다 |
| `results/<시각>/` | 실행 결과: `report.md`(보고서용 표), `cases.csv`(요청별), `runs.jsonl`(날 답) |

## 명령 (저장소 폴더에서)

| 할 일 | 명령 |
|---|---|
| 채점기 테스트 | `.venv\Scripts\python chat_eval/test_eval_chat.py` |
| 호출 수와 크기만 보기 | `.venv\Scripts\python chat_eval/eval_chat.py --dry-run` |
| 한 요청에 보낼 글 보기 | `.venv\Scripts\python chat_eval/eval_chat.py --show lock-07` |
| 전체 한 번 (**API 비용**) | `.venv\Scripts\python chat_eval/eval_chat.py` |
| 흔들림 보기 | `.venv\Scripts\python chat_eval/eval_chat.py --repeat 5 --only 난이도 상대_변경` |
| PC의 Claude Code로 부르기 | `--backend cli` |
| 다시 부르지 않고 재채점 | `--rescore chat_eval/results/<시각>/runs.jsonl` |

## 채점

- 통과: 그 요청에 적은 검사를 모두 통과. JSON 형식은 편집기가 코드 블록 안의 JSON도 쓰므로 따로 센다.
- 값은 "적용한 뒤의 값"으로 본다. 지금과 같은 값을 다시 넣어도 바꾼 것으로 치지 않는다. 자동(null)은 지금 맵의 타일 수로 비교한다.
- 난이도는 다섯 기준(아이템, 적, 구멍, 발판 크기, 발판 간격) 중 반대로 움직인 것이 없어야 한다. 플랫폼 값 0은 최소면 "제한 없음(1)", 최대면 "무한"으로 본다.
- 기대값을 고쳤으면 `--rescore`로 저장한 답을 다시 채점한다. 모호한 요청의 기대 범위는 팀이 합의해서 고친다.
