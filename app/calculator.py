"""成长公式、组合识别、输入核验与四品质固定倍率校验。"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from app.constants import (
    BASE_STATS,
    CALIBRATABLE_QUALITIES,
    PATTERNS,
    PATTERN_MAP,
    QUALITY_MULTIPLIERS,
    QUALITY_ALIASES,
    STAT_LABELS,
)


@dataclass(frozen=True)
class PatternMatch:
    pattern: str
    prediction: dict[str, int]
    differences: dict[str, int]
    score: float


@dataclass(frozen=True)
class InputDiagnosis:
    """把“最优候选差额”翻译成面向使用者的输入核验提示。"""

    grade: str
    title: str
    message: str
    level_hint: int | None = None
    level_hint_pattern: str | None = None
    level_hint_score: float | None = None


@dataclass(frozen=True)
class ObservationCheck:
    """一条实测记录与当前模型之间的校验结果。"""

    state: str
    title: str
    message: str
    pattern: str | None
    prediction: dict[str, int] | None
    differences: dict[str, int] | None
    score: float | None


@dataclass(frozen=True)
class QualityCalibrationEstimate:
    """由绿心实测反推得到的倍率候选。"""

    quality: str
    multiplier: float | None
    score: float | None
    mean_abs_difference: float | None
    record_count: int
    partner_count: int
    pattern_by_partner: dict[str, str]
    confidence: str
    message: str


def normalize_race(value: object) -> str:
    """统一种族写法；未确认的记录不参与推算，但允许留档。"""
    text = str(value or "").strip()
    if text in {"", "未确定", "未确认"}:
        return "未确认"
    return "地" if text == "土" else text


def normalize_quality(value: object) -> str:
    """统一品质写法，并兼容旧版本误写的“黄心”。"""
    text = str(value or "").strip()
    return QUALITY_ALIASES.get(text, text)


def build_race_growth(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in catalog.get("growthRows", []):
        for race in row.get("races", []):
            result[normalize_race(race)] = row
    return result


def available_races(catalog: dict[str, Any]) -> list[str]:
    return sorted(build_race_growth(catalog))


def validate_level(value: object) -> int:
    try:
        level = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("等级请输入 1–25 的整数。") from exc
    if not 1 <= level <= 25:
        raise ValueError("等级请输入 1–25 的整数。")
    return level


def result_reference_levels(current_level: object, *, cap_level: int = 25) -> dict[str, int | None]:
    """返回结果区需要展示的动态参考等级。

    中位参考取“当前等级到满级（25级）”的离散中点：
    ``floor((当前等级 + 25) / 2)``。
    若中位等级与下一级重合、等于当前等级或已到满级，则不重复展示；
    这样 Lv.24 只保留满级结果，Lv.23 只保留 Lv.24 的下一级参考。
    """
    level = validate_level(current_level)
    if not 1 <= cap_level <= 25:
        raise ValueError("满级上限必须在 1–25 之间。")
    if level > cap_level:
        raise ValueError("当前等级不能高于满级上限。")

    next_level = level + 1 if level + 1 < cap_level else None
    median_level = (level + cap_level) // 2
    if median_level <= level or median_level >= cap_level or median_level == next_level:
        median_level = None
    return {"median": median_level, "next": next_level}


def _coerce_multiplier(value: object) -> float | None:
    """兼容 {质量: 0.8} 与 {质量: {multiplier: 0.8}} 两种保存格式。"""
    if isinstance(value, Mapping):
        value = value.get("multiplier")
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def resolve_quality_multipliers(calibrations: Mapping[str, object] | None = None) -> dict[str, float]:
    """返回当前可用品质倍率。

    ``QUALITY_MULTIPLIERS`` 是内置基准。品质校准页保存的最新估算值会以
    ``quality_calibration.json`` 的形式传入并覆盖对应品质；四种品质都允许
    重新估算，以便后续内测/实测数据继续收敛。
    """
    result = dict(QUALITY_MULTIPLIERS)
    for raw_quality, value in (calibrations or {}).items():
        quality = normalize_quality(raw_quality)
        if quality not in QUALITY_MULTIPLIERS:
            continue
        multiplier = _coerce_multiplier(value)
        if multiplier is not None:
            result[quality] = multiplier
    return result


def quality_multiplier(quality: str, multipliers: Mapping[str, object] | None = None) -> float:
    quality = normalize_quality(quality)
    values = resolve_quality_multipliers(multipliers)
    if quality not in values:
        raise ValueError("品质无效，请选择紫、橙、蓝或绿。")
    return float(values[quality])


def get_growth(catalog: dict[str, Any], race: str, pattern: str) -> dict[str, float]:
    race = normalize_race(race)
    by_race = build_race_growth(catalog)
    if race not in by_race:
        raise ValueError("请先确认种族后再推算。")
    if pattern not in PATTERN_MAP:
        raise ValueError("请先自动识别或在成长组合下拉框中选一项。")
    _, hp_key, atk_key, spd_key, _ = PATTERN_MAP[pattern]
    row = by_race[race]
    return {
        "hp": float(row["hp"][hp_key]),
        "atk": float(row["atk"][atk_key]),
        "spd": float(row["spd"][spd_key]),
    }


def _floor_stat(base: float, level: int, growth: float, multiplier: float) -> int:
    return math.floor(base + level * growth * multiplier + 1e-9)


def predict_stats(
    catalog: dict[str, Any],
    race: str,
    pattern: str,
    quality: str,
    level: object,
    *,
    quality_multipliers: Mapping[str, object] | None = None,
) -> dict[str, int]:
    checked_level = validate_level(level)
    quality = normalize_quality(quality)
    growth = get_growth(catalog, race, pattern)
    multiplier = quality_multiplier(quality, quality_multipliers)
    return {
        stat: _floor_stat(BASE_STATS[stat], checked_level, growth[stat], multiplier)
        for stat in BASE_STATS
    }


def _score_differences(
    catalog: dict[str, Any],
    race: str,
    pattern: str,
    multiplier: float,
    differences: Mapping[str, int],
) -> float:
    growth = get_growth(catalog, race, pattern)
    return sum(abs(differences[key]) / max(growth[key] * multiplier, 1.0) for key in differences)


def infer_patterns(
    catalog: dict[str, Any],
    race: str,
    quality: str,
    level: object,
    actual: dict[str, int | None],
    *,
    quality_multipliers: Mapping[str, object] | None = None,
) -> list[PatternMatch]:
    checked_level = validate_level(level)
    quality = normalize_quality(quality)
    multiplier = quality_multiplier(quality, quality_multipliers)
    supplied = {key: value for key, value in actual.items() if value is not None}
    if not supplied:
        raise ValueError("请至少填写气血、攻击、速度中的一项。")
    matches: list[PatternMatch] = []
    for pattern, *_ in PATTERNS:
        prediction = predict_stats(
            catalog, race, pattern, quality, checked_level, quality_multipliers=quality_multipliers,
        )
        diffs = {key: int(supplied[key]) - prediction[key] for key in supplied}
        score = _score_differences(catalog, race, pattern, multiplier, diffs)
        matches.append(PatternMatch(pattern, prediction, diffs, score))
    return sorted(matches, key=lambda item: item.score)


def _format_diff(differences: Mapping[str, int]) -> str:
    return "、".join(f"{STAT_LABELS[key]} {value:+d}" for key, value in differences.items()) or "—"


def _best_level_match(
    catalog: dict[str, Any],
    race: str,
    quality: str,
    actual: dict[str, int | None],
    *,
    quality_multipliers: Mapping[str, object] | None = None,
) -> tuple[int, PatternMatch]:
    """扫描 1–25 级，找出最能解释当前面板的“等级 + 成长组合”。"""
    best: tuple[int, PatternMatch] | None = None
    for candidate_level in range(1, 26):
        candidate = infer_patterns(
            catalog, race, quality, candidate_level, actual, quality_multipliers=quality_multipliers,
        )[0]
        if best is None or candidate.score < best[1].score:
            best = (candidate_level, candidate)
    assert best is not None
    return best


def diagnose_input(
    catalog: dict[str, Any],
    race: str,
    quality: str,
    level: object,
    actual: dict[str, int | None],
    matches: list[PatternMatch] | None = None,
    *,
    quality_multipliers: Mapping[str, object] | None = None,
) -> InputDiagnosis:
    """根据第一候选的差额，判断当前输入是否可信，并给出可操作的复核建议。"""
    checked_level = validate_level(level)
    current_matches = matches or infer_patterns(
        catalog, race, quality, checked_level, actual, quality_multipliers=quality_multipliers,
    )
    best = current_matches[0]
    supplied = {key: value for key, value in actual.items() if value is not None}
    max_error = max((abs(value) for value in best.differences.values()), default=0)
    biggest = sorted(best.differences, key=lambda key: abs(best.differences[key]), reverse=True)
    biggest_labels = "、".join(STAT_LABELS[key] for key in biggest[:2])
    diff_text = _format_diff(best.differences)

    if len(supplied) == 3:
        alternative_level, alternative = _best_level_match(
            catalog, race, quality, actual, quality_multipliers=quality_multipliers,
        )
        significantly_better = (
            alternative_level != checked_level
            and alternative.score <= 0.35
            and alternative.score + 0.85 < best.score
        )
        if significantly_better:
            return InputDiagnosis(
                grade="level",
                title="疑似等级填写错误",
                message=(
                    f"当前按 Lv.{checked_level} 的第一候选为 {best.pattern}，差额：{diff_text}，"
                    f"综合误差 {best.score:.3f}。若按 Lv.{alternative_level} 的 {alternative.pattern}，"
                    f"误差可降至 {alternative.score:.3f}；请优先核对等级。"
                ),
                level_hint=alternative_level,
                level_hint_pattern=alternative.pattern,
                level_hint_score=alternative.score,
            )

    if max_error <= 1 and best.score <= 0.20:
        return InputDiagnosis(
            grade="exact",
            title="高度吻合",
            message=f"第一候选 {best.pattern} 与当前面板几乎完全一致（{diff_text}，综合误差 {best.score:.3f}）。可直接采用。",
        )
    if max_error <= 3 and best.score <= 0.75:
        return InputDiagnosis(
            grade="allowed",
            title="允许范围内",
            message=(
                f"第一候选 {best.pattern} 的差额处于允许范围（{diff_text}，综合误差 {best.score:.3f}）。"
                "通常可由显示取整或读数微小偏差解释，建议保留截图即可。"
            ),
        )
    if max_error <= 6 and best.score <= 1.75:
        return InputDiagnosis(
            grade="attention",
            title="建议复核",
            message=(
                f"第一候选 {best.pattern} 的差额已超过取整允许范围（{diff_text}，综合误差 {best.score:.3f}）。"
                f"建议优先核对 {biggest_labels or '等级和基础属性'}。"
            ),
        )
    return InputDiagnosis(
        grade="warning",
        title="差额较大，先核对数据",
        message=(
            f"第一候选 {best.pattern} 的差额为 {diff_text}，综合误差 {best.score:.3f}。"
            "这通常表示等级或基础面板至少有一项填写不对；"
            f"优先核对等级，其次核对 {biggest_labels or '气血、攻击、速度'}。"
        ),
    )


def confidence_label(matches: list[PatternMatch]) -> str:
    if not matches:
        return "无法判断"
    best = matches[0]
    max_error = max((abs(value) for value in best.differences.values()), default=999)
    gap = (matches[1].score - best.score) if len(matches) > 1 else 1.0
    if max_error <= 1 and gap >= 0.35:
        return "高"
    if max_error <= 3 and gap >= 0.15:
        return "中"
    return "低（建议核对面板是否有额外加成）"


def format_stats(stats: Mapping[str, int | None]) -> str:
    return " / ".join("—" if stats.get(key) is None else str(stats[key]) for key in ("hp", "atk", "spd"))


def _as_full_actual(row: Mapping[str, Any]) -> dict[str, int] | None:
    try:
        return {key: int(row[key]) for key in ("hp", "atk", "spd")}
    except (KeyError, TypeError, ValueError):
        return None


def evaluate_observation(
    catalog: dict[str, Any],
    row: Mapping[str, Any],
    *,
    quality_multipliers: Mapping[str, object] | None = None,
) -> ObservationCheck:
    """计算一条实测记录的模型校验结果。

    四个品质均有固定倍率；未保存成长组合时，会先按当前面板自动找最优组合。
    """
    race = normalize_race(row.get("race", ""))
    quality = normalize_quality(row.get("quality", ""))
    actual = _as_full_actual(row)
    try:
        level = validate_level(row.get("level", ""))
    except ValueError:
        return ObservationCheck("missing", "待补等级", "等级应为 1–25 的整数。", None, None, None, None)
    if race == "未确认":
        return ObservationCheck("missing", "待补种族", "种族未确认，暂不能比较模型与实际面板。", None, None, None, None)
    if actual is None:
        return ObservationCheck("missing", "面板不完整", "气血、攻击、速度需完整填写后才能校验。", None, None, None, None)
    try:
        multiplier = quality_multiplier(quality, quality_multipliers)
    except ValueError:
        return ObservationCheck("uncalibrated", "待品质校准", f"{quality}心尚未采用成长倍率；可累积记录后在“品质校准”中估算。", None, None, None, None)

    pattern = str(row.get("pattern", "")).strip()
    if pattern not in PATTERN_MAP:
        matches = infer_patterns(
            catalog, race, quality, level, actual, quality_multipliers=quality_multipliers,
        )
        selected = matches[0]
        pattern = selected.pattern
        prediction = selected.prediction
        differences = selected.differences
        score = selected.score
    else:
        prediction = predict_stats(
            catalog, race, pattern, quality, level, quality_multipliers=quality_multipliers,
        )
        differences = {key: actual[key] - prediction[key] for key in actual}
        score = _score_differences(catalog, race, pattern, multiplier, differences)

    max_error = max(abs(value) for value in differences.values())
    diff_text = _format_diff(differences)
    if max_error <= 1 and score <= 0.20:
        return ObservationCheck("exact", "高度吻合", f"模型与实测几乎一致（{diff_text}，误差 {score:.3f}）。", pattern, prediction, differences, score)
    if max_error <= 3 and score <= 0.75:
        return ObservationCheck("allowed", "允许范围内", f"差额处于允许范围（{diff_text}，误差 {score:.3f}），通常可由显示取整解释。", pattern, prediction, differences, score)
    if max_error <= 6 and score <= 1.75:
        return ObservationCheck("attention", "建议复核", f"差额已超过取整允许范围（{diff_text}，误差 {score:.3f}）；建议核对等级、成长组合与基础面板。", pattern, prediction, differences, score)
    return ObservationCheck("warning", "差额较大", f"差额为 {diff_text}，误差 {score:.3f}；请优先核对等级、成长组合与基础面板。", pattern, prediction, differences, score)


def _calibration_rows(
    catalog: dict[str, Any],
    quality: str,
    observations: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    available = set(build_race_growth(catalog))
    rows: list[dict[str, Any]] = []
    for raw in observations:
        if normalize_quality(raw.get("quality", "")) != normalize_quality(quality):
            continue
        race = normalize_race(raw.get("race", ""))
        if race not in available:
            continue
        actual = _as_full_actual(raw)
        if actual is None:
            continue
        try:
            level = validate_level(raw.get("level", ""))
        except ValueError:
            continue
        name = str(raw.get("name", "")).strip() or "未命名伙伴"
        pattern = str(raw.get("pattern", "")).strip()
        rows.append({
            "name": name,
            "race": race,
            "level": level,
            "actual": actual,
            "pattern": pattern if pattern in PATTERN_MAP else "",
        })
    return rows


def _group_key(row: Mapping[str, Any]) -> tuple[str, str]:
    """同名伙伴可有多只个体：优先按 instance_id 跨等级归组。

    旧记录没有实例 ID 时兼容使用“名称＋种族”，避免历史数据失效。
    """
    instance_id = str(row.get("instance_id", "")).strip()
    if instance_id:
        return f"个体 {instance_id}", str(row["race"])
    return str(row["name"]), str(row["race"])


def _calibration_error_for_multiplier(
    catalog: dict[str, Any],
    grouped: Mapping[tuple[str, str], list[dict[str, Any]]],
    multiplier: float,
) -> tuple[float, float, dict[str, str]]:
    """固定一个倍率后，同名伙伴跨等级保持一个成长组合，整体求最小误差。"""
    total_normalized = 0.0
    raw_abs_values: list[int] = []
    selected_patterns: dict[str, str] = {}
    for (name, race), rows in grouped.items():
        forced = {row["pattern"] for row in rows if row.get("pattern") in PATTERN_MAP}
        candidates = list(forced) if len(forced) == 1 else [item[0] for item in PATTERNS]
        best: tuple[float, list[int], str] | None = None
        for pattern in candidates:
            growth = get_growth(catalog, race, pattern)
            normalized = 0.0
            raw_abs: list[int] = []
            for row in rows:
                for stat in ("hp", "atk", "spd"):
                    predicted = _floor_stat(BASE_STATS[stat], int(row["level"]), growth[stat], multiplier)
                    difference = int(row["actual"][stat]) - predicted
                    raw_abs.append(abs(difference))
                    normalized += abs(difference) / max(growth[stat] * multiplier, 1.0)
            candidate = (normalized, raw_abs, pattern)
            if best is None or candidate[0] < best[0]:
                best = candidate
        assert best is not None
        total_normalized += best[0]
        raw_abs_values.extend(best[1])
        selected_patterns[f"{name}｜{race}"] = best[2]
    mean_abs = (sum(raw_abs_values) / len(raw_abs_values)) if raw_abs_values else float("inf")
    return total_normalized, mean_abs, selected_patterns


def estimate_quality_multiplier(
    catalog: dict[str, Any],
    quality: str,
    observations: Iterable[Mapping[str, Any]],
) -> QualityCalibrationEstimate:
    """用内测＋实测估算指定品质的最新成长倍率。

    算法在 0.40–1.30 范围扫描倍率；同一“个体ID＋种族”的多条跨等级记录
    强制使用同一成长组合，避免把每一条记录单独“凑答案”。已有明确成长组合的
    记录会优先固定该组合。估算值仅在用户点击“保存估算”后写入本地校准文件。
    """
    quality = normalize_quality(quality)
    if quality not in QUALITY_MULTIPLIERS:
        raise ValueError("请先选择紫、橙、蓝或绿。")
    rows = _calibration_rows(catalog, quality, observations)
    if not rows:
        return QualityCalibrationEstimate(
            quality, None, None, None, 0, 0, {}, "无样本",
            f"还没有可用于{quality}心校准的完整实测。需填写种族、等级、气血、攻击、速度。",
        )
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(_group_key(row), []).append(row)

    # 粗扫先定位，细扫再给出可读且稳定的四位小数倍率。
    best: tuple[float, float, float, dict[str, str]] | None = None
    for step in range(4000, 13001, 10):  # 0.400–1.300，步长 0.001
        multiplier = step / 10000.0
        score, mean_abs, pattern_map = _calibration_error_for_multiplier(catalog, grouped, multiplier)
        candidate = (score, multiplier, mean_abs, pattern_map)
        if best is None or candidate[0] < best[0]:
            best = candidate
    assert best is not None
    center = best[1]
    start = max(0.40, center - 0.002)
    end = min(1.30, center + 0.002)
    for index in range(int(round(start * 10000)), int(round(end * 10000)) + 1):
        multiplier = index / 10000.0
        score, mean_abs, pattern_map = _calibration_error_for_multiplier(catalog, grouped, multiplier)
        candidate = (score, multiplier, mean_abs, pattern_map)
        if candidate[0] < best[0] - 1e-9 or (abs(candidate[0] - best[0]) <= 1e-9 and candidate[1] < best[1]):
            best = candidate

    score, multiplier, mean_abs, pattern_map = best
    if len(rows) == 1:
        confidence = "单样本暂定"
        message = f"基于 1 条完整{quality}心实测，估算倍率约为 {multiplier:.4f}。单样本可能与成长组合混淆，建议再录入同一伙伴其他等级或另一只伙伴后再采用。"
    elif mean_abs <= 1.0 and score / max(len(rows), 1) <= 0.35:
        confidence = "可信"
        message = f"基于 {len(rows)} 条、{len(grouped)} 只伙伴实测，估算倍率约为 {multiplier:.4f}；平均绝对差额 {mean_abs:.2f}，拟合较稳定。"
    elif mean_abs <= 3.0:
        confidence = "可用，建议复核"
        message = f"基于 {len(rows)} 条、{len(grouped)} 只伙伴实测，估算倍率约为 {multiplier:.4f}；平均绝对差额 {mean_abs:.2f}。建议补充更多跨等级样本。"
    else:
        confidence = "待复核"
        message = f"基于 {len(rows)} 条实测得到倍率 {multiplier:.4f}，但平均绝对差额仍有 {mean_abs:.2f}。请先核对等级、种族、成长组合和是否存在外部加成。"
    return QualityCalibrationEstimate(
        quality, multiplier, score, mean_abs, len(rows), len(grouped), pattern_map, confidence, message,
    )
