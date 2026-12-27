"""사용자의 말을 맵 파라미터로 바꾼다.

.env에 API 키가 있으면 Claude API를, 없으면 PC에 설치된 Claude Code를 쓴다. 키가 만료됐으면 편집기는 Claude Code로 넘어가고 챗에 알린다.
AI는 값만 제안하고, 여기서 이름과 범위를 검사한 값만 편집기에 넘긴다. AI에게 파일이나 명령 도구는 주지 않는다.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
PROMPT_FILE = os.path.join(ROOT, 'ai_prompt.md')
API_URL = 'https://api.anthropic.com/v1/messages'
TIME_LIMIT = 120

# 이름 -> (최소, 최대). 타일 수는 None(자동)도 된다
COUNTS = {'item': (0, 20), 'gap': (0, 24), 'brick': (0, 40), 'pipe': (0, 6), 'enemy': (0, 20), 'block': (0, 40)}
NUMBERS = {'cols': (16, 64), 'platformMin': (0, 8), 'platformMax': (0, 16), 'platformGap': (0, 8), 'platformGapMax': (0, 12), 'maxStep': (0, 3),
           'safeStart': (0, 16)}
MAX_LOCKS = 8    # app.MAX_LOCKS와 같다


NOT_SIGNED_IN = 'Claude Code에 로그인되어 있지 않습니다. 명령 창에서 claude를 실행해 로그인해 주세요.'
API_ERRORS = {401: 'API 키가 올바르지 않습니다. .env 파일의 ANTHROPIC_API_KEY를 확인해 주세요.',
              403: '이 API 키로는 쓸 수 없는 기능입니다. Claude Console에서 키의 권한을 확인해 주세요.',
              404: '모델을 찾지 못했습니다. .env 파일의 MAP_AI_MODEL을 확인해 주세요.',
              429: 'API 사용 한도에 걸렸습니다. 잠시 뒤 다시 보내 주세요.',
              529: 'Claude API가 붐빕니다. 잠시 뒤 다시 보내 주세요.'}


class BadKey(RuntimeError):
    """API 키가 만료됐거나 틀렸다(401)."""


def setting(name, default=None):
    """.env의 값, 없으면 환경 변수. 매번 새로 읽어서 .env를 고치면 바로 적용된다."""
    try:
        with open(os.path.join(ROOT, '.env'), encoding='utf-8-sig') as f:
            for line in f:
                key, sep, value = line.strip().partition('=')
                if sep and key.strip() == name and value.strip():
                    return value.strip().strip('"\'')
    except OSError:
        pass
    return os.environ.get(name) or default


def _call_api(key, prompt):
    with open(PROMPT_FILE, encoding='utf-8') as f:
        rules = f.read()
    body = {'model': setting('MAP_AI_MODEL', 'claude-sonnet-5-5'), 'max_tokens': 4000, 'system': rules,
            'messages': [{'role': 'user', 'content': prompt}]}
    request = urllib.request.Request(API_URL, json.dumps(body).encode('utf-8'), {
        'Content-Type': 'application/json', 'x-api-key': key, 'anthropic-version': '2023-06-01'})
    try:
        with urllib.request.urlopen(request, timeout=TIME_LIMIT) as response:
            answer = json.load(response)
    except urllib.error.HTTPError as err:
        try:
            detail = json.load(err)['error']['message']
        except (ValueError, KeyError, TypeError):
            detail = '오류 번호 %d' % err.code
        kind = BadKey if err.code == 401 else RuntimeError
        raise kind(API_ERRORS.get(err.code) or 'AI를 부르지 못했습니다. ' + detail[:300]) from None
    except (OSError, ValueError):
        raise RuntimeError('Claude API에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.') from None
    return ''.join(block.get('text', '') for block in answer.get('content', []) if block.get('type') == 'text')


def _run(args, text=None, limit=20):
    path = shutil.which('claude')
    if path is None:
        raise RuntimeError('.env 파일에 ANTHROPIC_API_KEY를 넣어 주세요. 넣는 방법은 README.md에 있습니다.')
    # 빈 폴더에서 실행해서 다른 프로젝트의 설정이 섞이지 않게 한다
    with tempfile.TemporaryDirectory() as folder:
        try:
            return subprocess.run([path, *args], input=text, capture_output=True, text=True, encoding='utf-8',
                                  errors='replace', timeout=limit, cwd=folder,
                                  creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired:
            raise RuntimeError('AI가 %d초 안에 답하지 않았습니다. 다시 보내 주세요.' % limit) from None


def status():
    """챗을 쓸 수 있으면 None, 아니면 이유. API 키가 맞는지는 처음 부를 때 알 수 있다."""
    if setting('ANTHROPIC_API_KEY'):
        return None
    try:
        done = _run(['auth', 'status'])
    except RuntimeError as err:
        return str(err)
    if done.returncode != 0:
        return NOT_SIGNED_IN
    return None


def ask(message, state, history, fallback=False):
    """{'reply': 할 말, 'set': 검사를 통과한 변경 값, 'make': 맵을 만들지, 'keep': 지금 맵을 유지하며 고칠지}

    fallback이 참이면 API 키가 만료됐을 때 Claude Code로 다시 묻고 'notice'에 알릴 말을 담는다.
    평가 도구는 어느 경로를 쟀는지 섞이지 않게 끄고 쓴다.
    """
    talk = ''.join('%s: %s\n' % ('사용자' if one['role'] == 'user' else '도우미', one['text']) for one in history[-12:])
    prompt = '## 현재 상태\n%s\n\n## 지금까지의 대화\n%s\n## 이번 말\n%s\n' % (
        json.dumps(state, ensure_ascii=False, indent=1), talk or '(없음)\n', message)
    key = setting('ANTHROPIC_API_KEY')
    if not key:
        return parse(_call_claude_code(prompt))
    try:
        return parse(_call_api(key, prompt))
    except BadKey as err:
        if not fallback or shutil.which('claude') is None:
            raise
        try:
            answer = parse(_call_claude_code(prompt))
        except RuntimeError as other:
            raise RuntimeError('%s Claude Code로도 연결하지 못했습니다. %s' % (err, other)) from None
    return {**answer, 'notice': 'API 키가 만료됐거나 올바르지 않아서 이 PC의 Claude Code로 답했습니다. API 크레딧 대신 Claude 구독 사용량을 씁니다.'}


def _call_claude_code(prompt):
    done = _run(['-p', '--output-format', 'json', '--model', setting('MAP_AI_MODEL', 'claude-sonnet-5-5'), '--tools', '', '--strict-mcp-config', '--safe-mode',
                 '--no-session-persistence', '--system-prompt-file', PROMPT_FILE],
                prompt, TIME_LIMIT)
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        reason = (done.stderr or done.stdout).strip()[:300]
        if 'unknown option' in reason:
            reason = 'Claude Code가 오래된 버전입니다. 명령 창에서 claude update를 실행해 주세요.'
        raise RuntimeError('AI를 부르지 못했습니다. ' + reason) from None
    text = str(answer.get('result') or '')
    if answer.get('is_error') or done.returncode != 0:
        raise RuntimeError(NOT_SIGNED_IN if 'Not logged in' in text else 'AI를 부르지 못했습니다. ' + text[:300])
    return text


def parse(text):
    """AI의 답에서 JSON을 꺼내 검사한다. JSON이 아니면 말만 전달한다."""
    found = re.search(r'\{.*\}', text, re.S)
    try:
        data = json.loads(found.group()) if found else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return {'reply': text.strip()[:500] or '답을 이해하지 못했습니다. 다시 말해 주세요.', 'set': {}, 'make': False, 'keep': False}
    return {'reply': str(data.get('reply') or '')[:500], 'set': clean(data.get('set')), 'make': data.get('make') is True,
            'keep': data.get('keep') is True}


def clean(values):
    """아는 이름과 올바른 형식의 값만 남기고, 숫자는 범위 안으로 맞춘다."""
    result = {}
    for name, value in (values if isinstance(values, dict) else {}).items():
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        if name in COUNTS and (value is None or is_number):
            low, high = COUNTS[name]
            result[name] = None if value is None else min(max(low, round(value)), high)
        elif name in NUMBERS and (value is None or is_number):
            low, high = NUMBERS[name]
            value = min(max(low, round(value or 0)), high)
            # 플랫폼 크기와 간격 1은 제한이 없는 것과 같다
            if value == 1 and name.startswith('platform'):
                value = 0
            result[name] = value
        elif name == 'keepHeight' and isinstance(value, bool):
            result[name] = value
        elif name == 'section':
            if value is None:
                result[name] = None
            elif is_area(value):
                result[name] = value
        elif name == 'locks':
            # 목록 전체를 바꾼다. null이나 []는 잠금을 모두 푼다. 잘못된 구간은 빼고, MAX_LOCKS개까지만 받는다
            if value is None:
                result[name] = []
            elif isinstance(value, list):
                result[name] = [one for one in value if is_area(one)][:MAX_LOCKS]
    return result


def is_area(value):
    """[첫 열, 마지막 열] 또는 [첫 열, 마지막 열, 첫 행, 마지막 행]. 1부터 센다."""
    return (isinstance(value, list) and len(value) in (2, 4)
            and all(isinstance(one, int) and not isinstance(one, bool) for one in value)
            and 1 <= value[0] <= value[1] and (len(value) == 2 or 1 <= value[2] <= value[3]))
