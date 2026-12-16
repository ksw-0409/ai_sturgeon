# ai_sturgeon

[Sturgeon](https://github.com/crowdgames/sturgeon-pub)(Seth Cooper, MIT)에서 **핵심 맵 생성 기능만** 남긴 축소판입니다.
원본 커밋 `eb3524b`(2026-11-14) 기준입니다. 조건 9가지에서 원본과 결과가 같은 것을 확인한 뒤 솔버를 clingo로 바꿨습니다.
그래서 지금은 같은 번호라도 원본과 다른 맵이 나오지만, 지키는 규칙은 같습니다.

## 설치 (Windows)

Python 3.10~3.14가 필요합니다. 이 폴더에서 실행하세요.

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

브라우저에 맵 편집기가 열립니다.

- **맵 만들기:** 타일 수를 정하고 누릅니다. 타일 수는 `자동`이면 샘플과 비슷하게 나옵니다.
- **샘플 높이 지키기:** 켜 두면 블록이 학습한 맵과 같은 높이에만 나옵니다. 끄면 아무 높이에나 나옵니다.
- **시작 안전 구역:** 시작에서 정한 칸 수 안에는 구멍과 적이 나오지 않습니다. 0까지 줄이면 꺼집니다.
- **구간만 다시 만들기:** 맵을 가로로 끌어 구간을 고릅니다. 나머지는 그대로 둡니다.
- **내 맵으로 학습:** 맵 이미지와 lvl 파일을 고르면 그 그림 타일로 새 맵을 만듭니다. 아래 설명을 보세요.
- **되돌리기:** 아래 목록에서 이전 맵을 누릅니다.
- **저장:** 보고 있는 맵을 JSON으로 저장합니다.

## 내 맵으로 학습하기

같은 맵의 **이미지**와 **lvl 파일**을 하나씩 고르면 바로 학습합니다. `samples/platform.png`와 `samples/platform.lvl`로 시험해 볼 수 있습니다.

원본 Sturgeon처럼 두 파일을 같은 위치끼리 겹쳐서, 어떤 그림이 땅이고 아이템인지 lvl의 글자로 알아냅니다.
맵은 두 단계로 만듭니다. 먼저 lvl로 글자 맵을 만들고, 그 위에 이어지는 모양이 맞게 그림을 입힙니다.
타일 크기는 lvl의 칸 수로 계산합니다.

- 이미지: 가로로 진행하는 맵 전체, 원본 크기(PNG 추천). 크기는 정확히 lvl 칸 수 × 타일 크기여야 합니다.
- lvl: 한 글자가 한 칸인 텍스트 파일. 세로 4~32칸, 모든 줄의 길이가 같아야 합니다.
- 시작 `{`과 끝 `}`은 없어도 됩니다. 없으면 땅을 딛고 선 곳 중에서 고릅니다.

저장한 JSON에는 칸별 그림 번호(`images`)와 타일 그림(`tileset`)이 함께 들어갑니다.

## 명령으로 쓰기

`python generate.py`를 실행하면 화면에 맵이 나오고 `output/map.json`과 `output/map.lvl`이 저장됩니다.

## 사용 예

| 하고 싶은 것 | 명령 |
|---|---|
| 기본 맵 (14행 32열) | `python generate.py` |
| 다른 맵 | `python generate.py --seed 2` |
| 아이템 블록 8~10개 | `python generate.py --count Q 8 10` |
| 구멍 6~9칸 | `python generate.py --count - 6 9 13,0,14,32` |
| 오른쪽 절반에만 구멍 | `python generate.py --count - 0 0 13,0,14,16 --count - 5 8 13,16,14,32` |
| 벽돌 줄이기 | `python generate.py --less S` |

영역은 `행시작,열시작,행끝,열끝`이고 끝 값은 포함하지 않습니다. 맨 아래 바닥이 13행입니다.
전체 옵션은 `python generate.py --help`로 봅니다.

## 타일

| 기호 | 뜻 |
|---|---|
| `-` | 빈 칸 |
| `X` | 바닥, 단단한 블록 |
| `S` | 벽돌 |
| `Q` | 아이템 블록 |
| `<>[]` | 파이프 |
| `{` `}` | 시작, 끝 |
| `E` | 적 (지나갈 수 있음) |
| `o` | 동전 (지나갈 수 있음) |
| `?` | 아이템 블록 (`Q`와 같이 셈) |

그 밖의 글자는 모두 막힌 칸으로 봅니다.

기본 샘플에는 적이 없습니다. 적을 `E`로 적은 lvl을 쓰면 적 수도 조절할 수 있습니다.

## 구조

| 파일 | 역할 | 원본 |
|---|---|---|
| `app.py`, `web/index.html` | 맵 편집기 화면 | 새로 만듦 |
| `generate.py` | 실행 파일. 다른 코드에서는 `generate()`를 부르면 됨 | `scheme2output.py` |
| `sturgeon_core/learn.py` | 샘플에서 타일, 패턴, 분포 추출 | `input2tile.py`, `tile2scheme.py` |
| `sturgeon_core/images.py` | 맵 이미지와 lvl을 겹쳐 타일로 자르기 | `input2tile.py` |
| `sturgeon_core/generator.py` | 규칙을 제약으로 변환, 결과 추출 | `util_generator.py`, `util_custom.py` |
| `sturgeon_core/moves.py` | 점프와 걷기 규칙 | `util_reach.py` |
| `sturgeon_core/solver.py` | clingo 솔버 | `util_solvers.py` |
| `sturgeon_core/common.py` | 타일 기호, 파일 읽기 | `util_common.py` |

뺀 기능: 그래프 생성, MKIII·MKIV, 시공간 패턴, 여러 게임 섞기, 원본 편집기와 탐색기, 다른 솔버, 다른 이동 규칙.

원본과 일부러 다르게 한 점:

- 시작 안전 구역 제약을 새로 넣었습니다.
- `--count`, `--more`, `--less`로 조절하는 타일은 분포 맞추기에서 제외합니다. 두 조건이 싸우면 매우 느려집니다.
- 솔버는 빠른 방식(usc)으로 먼저 풀고, 늦어지면 중간 답을 낼 수 있는 방식(bb)으로 바꿉니다.
- 경로는 솔버가 찾은 것 대신, 완성된 맵에서 최단 경로를 다시 찾습니다.

## 알아둘 점

- 32열 맵은 보통 1~3초 걸립니다. 조건이 많거나 파이프를 많이 요청하면 더 걸리고, 60초 안에 못 찾으면 안내가 나옵니다.
- 테스트: `python tests/test_core.py`
- `samples/platform.*`의 그림은 무료 에셋인 [Kenney](https://kenney.nl)의 것입니다.
- `samples/mario-1-1-generic.lvl`은 [VGLC](https://github.com/TheVGLC/TheVGLC)의 슈퍼 마리오 1-1 데이터입니다. 결과물을 공개할 때는 직접 만든 샘플로 바꾸세요.

- 남의 게임 이미지로 만든 결과물은 공개하지 마세요. 공개용은 직접 그린 타일이나 [Kenney](https://kenney.nl) 같은 무료 에셋을 쓰세요.

## 참고 문헌

Seth Cooper. 2022. "Sturgeon: Tile-Based Procedural Level Generation via Learned and Designed Constraints." AIIDE 18(1), 26-36.
