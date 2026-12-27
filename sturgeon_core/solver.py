"""제약을 답 집합 프로그래밍(ASP) 규칙으로 바꿔 clingo로 푼다. (원본 util_solvers.py의 clingo-be)

변수는 양의 정수이고, 부호를 뒤집으면 부정이다.
weight가 None이면 반드시 지킬 제약, 정수이면 어길 때 드는 벌점이다.
"""
import os
import time

import clingo

from .common import check

FAST_PART = 0.25    # 제한 시간 중 빠른 방식(usc)에 쓸 비율
POLISH_ALONE = 2    # polish일 때 usc를 혼자 돌릴 시간(초). 이 안에 풀리면 같은 난수 번호에서 늘 같은 맵이 나온다
POLISH_FAST = 30    # 그 뒤 여러 스레드로 usc를 돌릴 최대 시간(초)
QUICK_POLISH = 20   # quick일 때의 POLISH_FAST
THREADS = min(4, os.cpu_count() or 1)
GOOD_ENOUGH = 10    # bb 방식에서 답을 찾은 뒤 더 나은 답을 찾아볼 최대 시간(초)
QUICK_FAST = 6      # quick일 때 빠른 방식(usc)에 쓸 최대 시간(초)
QUICK_ENOUGH = 4    # quick일 때의 GOOD_ENOUGH


class Solver:
    def __init__(self, seed=None):
        self._ctl = clingo.Control(['--configuration=trendy', '--seed=%d' % (seed or 0)])  # trendy가 가장 빨랐음
        self._backend = self._ctl.backend()
        self._backend.__enter__()
        self._true = None        # 찾은 답에서 참인 변수들
        self._atoms = []
        self.objective = None    # 어긴 소프트 제약의 벌점 합
        self.optimal = False     # 벌점이 더 낮은 답이 없다고 확인했는지

    def make_var(self):
        atom = self._backend.add_atom()
        self._backend.add_rule([atom], choice=True)
        self._atoms.append(atom)
        return atom

    def make_conj(self, lits):
        """모든 lits가 참일 때만 참인 변수."""
        check(len(lits) > 0, '빈 조건')
        if len(lits) == 1:
            return lits[0]
        conj = self.make_var()
        for lit in lits:
            self._forbid([conj, -lit])
        self._forbid([-conj] + list(lits))
        return conj

    def implies_any(self, lit, outs, weight=None):
        """lit이면 outs 중 하나 이상이 참."""
        self._forbid([lit] + [-out for out in outs], self._penalty(weight))

    def count(self, lits, lo, hi, weight=None):
        """참인 lits의 개수가 lo 이상 hi 이하."""
        lits = list(lits)
        check(0 <= lo <= hi, '개수 범위가 잘못됨: %d~%d' % (lo, hi))
        check(lo <= len(lits), '%d개가 필요하지만 놓을 수 있는 곳이 %d칸뿐임' % (lo, len(lits)))
        if lo == 0 and hi >= len(lits):
            return

        penalty = self._penalty(weight)
        if lo == 1:
            self._forbid([-lit for lit in lits], penalty)
        elif lo > 1:
            self._backend.add_weight_rule(penalty, len(lits) + 1 - lo, [(-lit, 1) for lit in lits])
        if hi < len(lits):
            self._backend.add_weight_rule(penalty, hi + 1, [(lit, 1) for lit in lits])

    def _penalty(self, weight):
        """하드 제약이면 빈 목록, 소프트 제약이면 어겼을 때 참이 되는 변수."""
        if weight is None:
            return []
        var = self.make_var()
        self._backend.add_minimize(1, [(var, weight)])
        return [var]

    def _forbid(self, lits, penalty=()):
        """lits가 모두 참인 경우를 금지한다. penalty가 있으면 벌점을 내고 허용한다."""
        self._backend.add_rule(list(penalty), list(lits))

    def solve(self, time_limit=120, partial=False, quick=False, polish=False):
        """답을 찾으면 True, 없으면 False. 시간 안에 하나도 못 찾으면 TimeoutError.

        usc는 새 맵에서 빠르지만 중간 답이 없고, bb는 답을 찾은 뒤 점점 개선한다.
        그래서 usc로 먼저 풀고 늦어지면 bb로 바꾼다. partial(일부가 고정된 맵)이면 polish가 아닌 한 bb만 쓴다.
        polish(플랫폼처럼 끝까지 다듬어야 지켜지는 조건이 있음)이면 usc를 여러 스레드로 더 돌린다. bb는 큰 맵에서 다듬는 도중에 끊긴다.
        quick이면 빠른 방식을 오래 붙잡지 않고, 답을 찾은 뒤에도 짧게만 개선한다.
        """
        self._backend.__exit__(None, None, None)
        done = False
        if polish:
            done = self._run('usc', min(POLISH_ALONE, time_limit / 6))
            if not done:    # usc는 운에 따라 오래 걸려서, 여러 스레드가 따로 찾다가 하나라도 끝나면 멈춘다
                self._ctl.configuration.solve.parallel_mode = '%d,compete' % THREADS
                done = self._run('usc', min(QUICK_POLISH if quick else POLISH_FAST, time_limit / 2))
            time_limit /= 3    # 남은 시간에는 bb로 쓸 수 있는 맵이라도 찾는다
        elif not partial:
            fast_limit = min(QUICK_FAST, time_limit * FAST_PART) if quick else time_limit * FAST_PART
            done = self._run('usc', fast_limit)
            time_limit -= fast_limit
        if not done:
            done = self._run('bb', time_limit, QUICK_ENOUGH if quick else GOOD_ENOUGH)
        if self._true is None and not done:
            raise TimeoutError
        self.optimal = done and self._true is not None
        return self._true is not None

    def _run(self, strategy, time_limit, good_enough=GOOD_ENOUGH):
        """끝까지 풀었으면 True. 시간이 다 되면 그때까지 찾은 답을 남기고 False."""
        self._ctl.configuration.solver.opt_strategy = strategy
        found_at = None

        def on_model(model):
            nonlocal found_at
            found_at = found_at or time.monotonic()
            self._true = {atom for atom in self._atoms if model.is_true(atom)}
            self.objective = sum(model.cost)

        began = time.monotonic()
        with self._ctl.solve(on_model=on_model, async_=True) as handle:
            while not handle.wait(0.1):
                now = time.monotonic()
                if now - began > time_limit or (found_at and now - found_at > good_enough):
                    handle.cancel()
                    return False
            return bool(handle.get().exhausted)

    def is_true(self, var):
        return (var in self._true) if var > 0 else (-var not in self._true)
