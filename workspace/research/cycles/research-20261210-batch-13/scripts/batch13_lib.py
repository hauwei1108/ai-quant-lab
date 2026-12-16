"""批次 13 的成交與統計函式。只算數字，不讀檔、不碰任何交易路徑。

分鐘棒以結束時間標記：標記 08:48 的那根涵蓋 08:47:00～08:48:00，它的開盤價是 08:47:00 的價。
"""
from __future__ import annotations

import math
import random
from typing import Any, Iterable, Sequence


def label_of(bar: dict[str, Any]) -> str:
    return str(bar["timestamp"])[11:16]


def by_label(bars: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {label_of(bar): bar for bar in bars}


def engine_day_flat(
    bars: Sequence[dict[str, Any]],
    side: str,
    entry_label: str,
    exit_label: str,
    stop_points: float,
    cost_points_per_side: float,
) -> dict[str, Any] | None:
    """回測 Engine 的日內成交：進場棒開盤進場，碰停損以停損價（跳空用開盤價）出場，否則出場棒收盤。

    與 strategy_api.day_flat_fixed_stop_fill（S3）及 day_session_short_intraday._short_path（D1）等價。
    """
    path = [bar for bar in bars if entry_label <= label_of(bar) <= exit_label]
    if not path or label_of(path[0]) != entry_label or label_of(path[-1]) != exit_label:
        return None
    sign = 1 if side == "long" else -1
    entry = float(path[0]["open"])
    stop = entry - sign * stop_points
    exit_price, reason = float(path[-1]["close"]), "time"
    for bar in path:
        touched = float(bar["low"]) <= stop if sign == 1 else float(bar["high"]) >= stop
        if touched:
            opening = float(bar["open"])
            exit_price = min(opening, stop) if sign == 1 else max(opening, stop)
            reason = "stop"
            break
    gross = sign * (exit_price - entry)
    return {
        "entry_price": entry,
        "exit_price": exit_price,
        "exit_reason": reason,
        "gross_pnl_points": gross,
        "net_pnl_points": gross - 2 * cost_points_per_side,
    }


def bot_path(
    sessions: Sequence[tuple[str, Sequence[dict[str, Any]]]],
    side: str,
    entry_label: str,
    exit_session: int | None,
    exit_label: str | None,
    stop_points: float,
    *,
    entry_phase_sessions: int,
    slippage: float = 2.0,
    fee_points: float = 8.0,
    later_check: str = "close",
) -> dict[str, Any] | None:
    """照 bot 的做法走一筆（tools/bot/lib/engine.py）。

    sessions：從進場那一盤開始、照時間排好的各盤 (名稱, 分鐘棒)。
    進場：第一盤裡標記 entry_label 的那根開盤價，做多加滑價、放空減滑價。
    停損：前 entry_phase_sessions 盤看每根的最低（放空為最高），之後只看 later_check
    指定的那個價（close：那一分鐘結束時的成交價；open：那一分鐘開始時的成交價）。
    停損成交：做多取 min(停損價, 當下價) 再減滑價；放空取 max 再加滑價。
    時間出場：第 exit_session 盤裡標記 exit_label 的那根開盤價，賣出減滑價、買回加滑價。
    exit_session 給 None 表示手上的分鐘棒到不了時間出場那一刻（後面的盤缺資料）：
    只有在這些盤裡先碰到停損才有結果。
    回傳 None 表示進場棒或出場棒不存在，或沒有時間出場又沒碰到停損。
    """
    if later_check not in ("close", "open"):
        raise ValueError("later_check must be close or open")
    sign = 1 if side == "long" else -1
    first = by_label(sessions[0][1]).get(entry_label)
    if first is None:
        return None
    if exit_session is not None and (exit_session >= len(sessions) or exit_label not in by_label(sessions[exit_session][1])):
        return None
    entry = float(first["open"]) + sign * slippage
    stop = entry - sign * stop_points

    def beyond(price: float) -> bool:
        return price <= stop if sign == 1 else price >= stop

    def stop_fill(current: float) -> float:
        base = min(stop, current) if sign == 1 else max(stop, current)
        return base - sign * slippage

    result: dict[str, Any] | None = None
    for position, (name, bars) in enumerate(sessions):
        if exit_session is not None and position > exit_session:
            break
        for bar in bars:
            label = label_of(bar)
            if position == 0 and _before(label, entry_label, name):
                continue
            opening, closing = float(bar["open"]), float(bar["close"])
            if position == exit_session and label == exit_label:
                result = {"exit_price": opening - sign * slippage, "exit_reason": "time", "exit_session": name, "exit_label": label}
                break
            if position < entry_phase_sessions:
                extreme = float(bar["low"]) if sign == 1 else float(bar["high"])
                if beyond(extreme):
                    result = {"exit_price": stop_fill(closing), "exit_reason": "stop", "exit_session": name, "exit_label": label}
                    break
            else:
                current = closing if later_check == "close" else opening
                if beyond(current):
                    result = {"exit_price": stop_fill(current), "exit_reason": "stop", "exit_session": name, "exit_label": label}
                    break
        if result is not None:
            break
    if result is None:
        return None
    gross = sign * (result["exit_price"] - entry)
    result.update(entry_price=entry, stop_price=stop, gross_pnl_points=gross, net_pnl_points=gross - fee_points)
    return result


def _before(label: str, reference: str, session_name: str) -> bool:
    """同一盤內 label 是否早於 reference。夜盤跨午夜：15:01～23:59 排在 00:00～05:00 之前。"""
    return _order(label, session_name) < _order(reference, session_name)


def _order(label: str, session_name: str) -> int:
    minutes = int(label[:2]) * 60 + int(label[3:])
    if session_name.endswith("night") and minutes <= 5 * 60:
        minutes += 24 * 60
    return minutes


def percentile_of(actual: float, draws: Iterable[float]) -> float:
    """actual 在 draws 裡的百分位：比它低的比例，加上相等的一半。"""
    values = list(draws)
    if not values:
        raise ValueError("no draws")
    below = sum(value < actual for value in values)
    equal = sum(value == actual for value in values)
    return 100.0 * (below + 0.5 * equal) / len(values)


def random_sums(pool: Sequence[float], count: int, draws: int, rng: random.Random) -> list[float]:
    """從池子不重複抽 count 筆加總，做 draws 次。"""
    if count > len(pool):
        raise ValueError("pool smaller than sample")
    return [sum(rng.sample(pool, count)) for _ in range(draws)]


def reading(percentile: float) -> str:
    if percentile >= 95:
        return "高於隨機"
    if percentile >= 50:
        return "分不出"
    return "不如隨機"


def max_drawdown(series: Sequence[float]) -> float:
    peak, cumulative, worst = 0.0, 0.0, 0.0
    for value in series:
        cumulative += value
        peak = max(peak, cumulative)
        worst = max(worst, peak - cumulative)
    return worst


def worst_window(series: Sequence[float], width: int) -> float:
    if len(series) < width:
        return sum(series)
    return min(sum(series[start:start + width]) for start in range(len(series) - width + 1))


def correlation(first: Sequence[float], second: Sequence[float]) -> float | None:
    count = len(first)
    if count != len(second) or count < 2:
        return None
    mean_a, mean_b = sum(first) / count, sum(second) / count
    var_a = sum((value - mean_a) ** 2 for value in first)
    var_b = sum((value - mean_b) ** 2 for value in second)
    if var_a == 0 or var_b == 0:
        return None
    cov = sum((a - mean_a) * (b - mean_b) for a, b in zip(first, second))
    return cov / math.sqrt(var_a * var_b)
