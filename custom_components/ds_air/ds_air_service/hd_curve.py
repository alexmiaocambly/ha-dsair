"""推断水热交换器是不是在「自动变水温」（按室外温度算目标水温）。

网关协议里没有这个开关，只能看水温是否跟着室外温度走。曲线是大金的出厂默认值
（HXY 手册的现场设定 3-00 ~ 3-03：室外 -10°C → 40°C、15°C → 25°C），线控器上还能整体加减最多 5°C。
安装时改过曲线的机器推断不出来，结果会一直是「不知道」。
"""

from __future__ import annotations

import time

LOW_OUTDOOR, HIGH_OUTDOOR = -10.0, 15.0
LOW_WATER, HIGH_WATER = 40.0, 25.0
MAX_SHIFT = 5
# 室外温度先变、水温过几十秒才跟上，所以同一个水温对不上曲线超过这么久，才认定是固定水温
MISMATCH_SECONDS = 90


def curve_water_temperature(outdoor: float) -> float:
    """出厂默认曲线在这个室外温度下的目标水温。"""
    outdoor = max(LOW_OUTDOOR, min(HIGH_OUTDOOR, outdoor))
    ratio = (outdoor - LOW_OUTDOOR) / (HIGH_OUTDOOR - LOW_OUTDOOR)
    return LOW_WATER + ratio * (HIGH_WATER - LOW_WATER)


class WaterCurveDetector:
    """每次读到完整状态（室外温度和水温是同一时刻的）就喂一次。"""

    def __init__(self) -> None:
        # True = 水温在跟着曲线走；False = 固定水温；None = 证据还不够
        self.following: bool | None = None
        self._shift: int | None = None
        self._points: set[tuple[float, float]] = set()
        self._mismatch: tuple[float, float] | None = None  # (水温, 从什么时候开始对不上)

    def reset(self) -> None:
        self.__init__()

    def feed(
        self, outdoor: float | None, water: float | None, now: float | None = None
    ) -> None:
        if outdoor is None or water is None:
            return
        diff = water - curve_water_temperature(outdoor)
        shift = round(diff)
        if abs(diff - shift) > 0.05 or abs(shift) > MAX_SHIFT:
            now = time.monotonic() if now is None else now
            if self._mismatch is None or self._mismatch[0] != water:
                self._mismatch = (water, now)
            elif now - self._mismatch[1] >= MISMATCH_SECONDS:
                self.following = False
                self._shift = None
                self._points.clear()
            return
        self._mismatch = None
        if shift != self._shift:
            # 刚改过加减值，或者固定水温碰巧落在曲线上：重新攒证据，先不改结论
            self._shift = shift
            self._points.clear()
        self._points.add((outdoor, water))
        # 手动只能设整数度，所以除了「室外变、水温按曲线跟着变」，还要出现过带小数的水温，
        # 否则 35°C / 38°C 这样的定时调温碰巧也会落在同一条线上
        waters = {point[1] for point in self._points}
        if len(waters) >= 2 and any(value != int(value) for value in waters):
            self.following = True
