"""타일 기호, 레벨 파일 읽기 같은 공통 코드."""

OPEN_TEXTS = '-Eo'  # 지나갈 수 있는 칸: 빈 칸, 적, 동전
EMPTY_TEXT = '-'
GROUND_TEXT = 'X'  # 땅
ENEMY_TEXT = 'E'
START_TEXT = '{'
GOAL_TEXT = '}'
ANY_TEXT = ','     # 레벨 틀(--level)에서 "아무 타일이나 가능"

VOID = -1          # 맵 바깥 칸


def check(cond, msg):
    if not cond:
        raise RuntimeError(msg)


def parse_level(text):
    """lvl 내용을 2차원 글자 목록으로 바꾼다. META 줄은 건너뛴다."""
    level = [list(line) for line in text.lstrip('\ufeff').splitlines() if line and not line.startswith('META')]
    check(len(level) > 0, 'lvl 파일이 비어 있습니다.')
    check(len({len(row) for row in level}) == 1, 'lvl 파일의 줄 길이가 서로 다릅니다.')
    return level


def read_level(filename):
    with open(filename, 'rt', encoding='utf-8') as f:
        return parse_level(f.read())


def level_to_str(level):
    return '\n'.join(''.join(row) for row in level)
