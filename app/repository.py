"""内置图鉴、用户扩展图鉴、内置补充资料与实测记录的读取/保存。"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from app.name_search import compact_text, display_partner_name, pinyin_initials
from app.constants import QUALITY_ALIASES, SEED_OBSERVATIONS
from app.paths import bundled_data_path, user_data_path, writable_data_dir

# catalog.json 是随程序发布的静态资料；其余 JSON 均为用户可写数据。
# 打包后用户数据保存于 %LOCALAPPDATA%\HuantangPartnerTool\data。
DATA_DIR = writable_data_dir()
CATALOG_PATH = bundled_data_path("catalog.json")
CUSTOM_CATALOG_PATH = user_data_path("custom_catalog.json", [])
BUILTIN_OVERRIDES_PATH = user_data_path("builtin_overrides.json", {})
USER_OBSERVATIONS_PATH = user_data_path("user_observations.json", [])
QUALITY_CALIBRATION_PATH = user_data_path("quality_calibration.json", {})

# 图鉴编辑窗口允许编辑的基础字段。名称是稳定键，不支持修改，避免实测记录失联。
EDITABLE_PARTNER_FIELDS = ("id", "scene", "race", "level", "category", "mark", "note")

# 内置图鉴的原有内容视为底库，不提供覆盖入口。仅当底库字段本来为空时，
# 才允许用户通过 builtin_overrides.json 补充资料。稀有标记属于底库判定，
# 不开放修改，避免把“空标记”误解成“缺失信息”。
BUILTIN_COMPLETABLE_FIELDS = ("id", "scene", "race", "level", "category", "note")


def _same_partner_name(left: object, right: object) -> bool:
    return compact_text(display_partner_name(left)) == compact_text(display_partner_name(right))


def _partner_key(name: object) -> str:
    return compact_text(display_partner_name(name))


def catalog_contains_partner(catalog: dict[str, Any], name: object) -> bool:
    """判断名称是否已在传入图鉴中收录。"""
    target = _partner_key(name)
    if not target:
        return False
    return any(_partner_key(row.get("name", "")) == target for row in catalog.get("partners", []))


def custom_catalog_contains_partner(rows: list[dict[str, Any]], name: object) -> bool:
    target = _partner_key(name)
    if not target:
        return False
    return any(_partner_key(row.get("name", "")) == target for row in rows)


def find_race_supplement_target(catalog: dict[str, Any], name: object, race: object) -> dict[str, Any] | None:
    """返回可由当前面板安全补全“种族”的图鉴条目。

    只处理图鉴中种族为空/未确认，且同名条目中不存在当前种族的情况。
    同名且有多个空种族条目时不猜测目标，交由用户在图鉴中手动编辑。
    该函数不会覆盖任何已有种族。
    """
    pure_name = display_partner_name(name)
    race_text = str(race or "").strip()
    if not pure_name or not race_text or race_text in {"未确认", "未确定"}:
        return None
    target = _partner_key(pure_name)
    rows = [
        dict(row) for row in catalog.get("partners", [])
        if _partner_key(row.get("name", "")) == target
    ]
    if not rows:
        return None

    def is_missing(value: object) -> bool:
        return str(value or "").strip() in {"", "未确认", "未确定"}

    # 当前种族已经在同名图鉴条目里，无需补充。
    if any(str(row.get("race", "")).strip() == race_text for row in rows):
        return None
    missing_rows = [row for row in rows if is_missing(row.get("race", ""))]
    if len(missing_rows) != 1:
        return None
    return missing_rows[0]


def load_catalog() -> dict[str, Any]:
    with CATALOG_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_custom_catalog() -> list[dict[str, Any]]:
    """读取本地扩展图鉴；不存在、损坏或旧格式时返回空列表。"""
    if not CUSTOM_CATALOG_PATH.exists():
        return []
    try:
        with CUSTOM_CATALOG_PATH.open("r", encoding="utf-8") as file:
            value = json.load(file)
        if isinstance(value, list):
            return [row for row in value if isinstance(row, dict)]
        if isinstance(value, dict) and isinstance(value.get("partners"), list):
            return [row for row in value["partners"] if isinstance(row, dict)]
    except (OSError, json.JSONDecodeError):
        pass
    return []


def save_custom_catalog(rows: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with CUSTOM_CATALOG_PATH.open("w", encoding="utf-8") as file:
        json.dump(rows, file, ensure_ascii=False, indent=2)


def load_builtin_overrides() -> dict[str, dict[str, Any]]:
    """读取内置图鉴的本地补充/修正资料。

    不直接改 catalog.json。这样可以保留原始 2024-07-12 底库，同时让用户为
    空白字段补信息或修正资料，更新程序也不会冲掉自己的改动。
    """
    if not BUILTIN_OVERRIDES_PATH.exists():
        return {}
    try:
        with BUILTIN_OVERRIDES_PATH.open("r", encoding="utf-8") as file:
            value = json.load(file)
        if not isinstance(value, dict):
            return {}
        result: dict[str, dict[str, Any]] = {}
        for key, item in value.items():
            if isinstance(item, dict) and str(key).strip():
                result[str(key)] = dict(item)
        return result
    except (OSError, json.JSONDecodeError):
        return {}


def save_builtin_overrides(rows: dict[str, dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with BUILTIN_OVERRIDES_PATH.open("w", encoding="utf-8") as file:
        json.dump(rows, file, ensure_ascii=False, indent=2)


def apply_builtin_overrides(catalog: dict[str, Any], overrides: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """在内存中把本地补充应用到内置图鉴，并给内置行标注 source=builtin。"""
    merged = copy.deepcopy(catalog)
    for row in merged.get("partners", []):
        key = _partner_key(row.get("name", ""))
        patch = overrides.get(key, {})
        if isinstance(patch, dict):
            for field in BUILTIN_COMPLETABLE_FIELDS:
                # 内置底库已有内容锁定；只对原始空字段应用本地补充。
                # 使用 `in` 以保留用户对“原本为空字段”的明确清空操作。
                original_value = row.get(field, "")
                if field in patch and not str(original_value or "").strip():
                    row[field] = patch[field]
        row["source"] = "builtin"
    return merged


def _editable_values(
    *,
    partner_id: object,
    scene: object,
    race: object,
    level: object,
    category: object,
    mark: object,
    note: object,
    source: str | None = None,
) -> dict[str, Any]:
    race_text = str(race or "").strip()
    if race_text in {"未确认", "未确定"}:
        race_text = ""
    values: dict[str, Any] = {
        "id": str(partner_id or "").strip(),
        "scene": str(scene or "").strip(),
        "race": race_text,
        "level": str(level or "").strip(),
        "category": str(category or "").strip(),
        "mark": "稀有" if bool(mark) else "",
        "note": str(note or "").strip(),
    }
    if source:
        values["source"] = source
    return values


def update_builtin_partner(
    overrides: dict[str, dict[str, Any]],
    *,
    name: object,
    partner_id: object,
    scene: object,
    race: object,
    level: object,
    category: object,
    mark: object,
    note: object,
    editable_fields: tuple[str, ...] | list[str] | set[str] | None = None,
) -> tuple[dict[str, dict[str, Any]], bool]:
    """保存内置伙伴的本地补充资料。

    ``editable_fields`` 由界面根据原始底库的空字段传入。这样即使旧版本
    的 overrides 文件里存在对非空字段的修改，也不会再新增此类覆盖。
    参数留空时保留旧调用方式，便于兼容已有脚本与测试。
    """
    pure_name = display_partner_name(name)
    key = _partner_key(pure_name)
    if not key:
        raise ValueError("伙伴名称不能为空。")
    values = _editable_values(
        partner_id=partner_id, scene=scene, race=race, level=level,
        category=category, mark=mark, note=note,
    )
    if editable_fields is not None:
        allowed = set(editable_fields) & set(BUILTIN_COMPLETABLE_FIELDS)
        # 只保存允许补充的字段；不写入“稀有”等锁定字段。
        values = {field: value for field, value in values.items() if field in allowed}
    old = overrides.get(key, {})
    # 合并原有补充字段，避免一次只改一个空字段时误删其他已补充字段。
    result = dict(overrides)
    merged = dict(old) if isinstance(old, dict) else {}
    merged.update(values)
    if old == merged:
        return overrides, False
    result[key] = merged
    return result, True


def merge_catalog(builtin_catalog: dict[str, Any], custom_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """返回用于界面与成长计算的合并图鉴。

    内置图鉴条目已被 apply_builtin_overrides 处理；同名自建条目仍不允许覆盖内置。
    """
    merged = copy.deepcopy(builtin_catalog)
    builtin_rows: list[dict[str, Any]] = []
    for raw in merged.get("partners", []):
        row = dict(raw)
        row["source"] = "builtin"
        builtin_rows.append(row)
    builtin_names = {_partner_key(row.get("name", "")) for row in builtin_rows}

    valid_custom: list[dict[str, Any]] = []
    seen_custom: set[str] = set()
    for raw_row in custom_rows:
        name = display_partner_name(raw_row.get("name", ""))
        key = _partner_key(name)
        if not key or key in builtin_names or key in seen_custom:
            continue
        row = dict(raw_row)
        row["name"] = name
        row.setdefault("id", "")
        row.setdefault("scene", "用户补充")
        row.setdefault("race", "")
        row.setdefault("level", "")
        row.setdefault("category", "用户新增")
        row.setdefault("mark", "")
        row.setdefault("note", "由本地保存建立；基础面板见实测记录。")
        row.setdefault("initials", "")
        row["source"] = "custom"
        valid_custom.append(row)
        seen_custom.add(key)
    merged["partners"] = [*builtin_rows, *valid_custom]
    return merged


def upsert_custom_partner(rows: list[dict[str, Any]], *, name: object, race: object) -> tuple[list[dict[str, Any]], bool, bool]:
    """把图鉴外伙伴写入本地扩展图鉴。"""
    pure_name = display_partner_name(name)
    if not pure_name:
        raise ValueError("请先填写伙伴名称。")
    race_text = str(race or "").strip()
    if race_text in {"未确认", "未确定"}:
        race_text = ""

    for row in rows:
        if _same_partner_name(row.get("name", ""), pure_name):
            changed = False
            if race_text and str(row.get("race", "")).strip() != race_text:
                row["race"] = race_text
                changed = True
            if row.get("source") != "custom":
                row["source"] = "custom"
                changed = True
            if "initials" not in row:
                row["initials"] = ""
                changed = True
            return rows, False, changed

    rows.append({
        "name": pure_name,
        "id": "",
        "scene": "用户补充",
        "race": race_text,
        "level": "",
        "category": "用户新增",
        "mark": "",
        "note": "由本地保存建立；基础面板见实测记录。",
        "initials": "",
        "source": "custom",
    })
    return rows, True, True


def delete_custom_partner(rows: list[dict[str, Any]], *, name: object) -> tuple[list[dict[str, Any]], bool]:
    pure_name = display_partner_name(name)
    if not pure_name:
        raise ValueError("伙伴名称不能为空。")
    new_rows = [row for row in rows if not _same_partner_name(row.get("name", ""), pure_name)]
    return new_rows, len(new_rows) != len(rows)


def migrate_observations_to_custom_catalog(
    *, builtin_catalog: dict[str, Any], custom_rows: list[dict[str, Any]], observations: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    """兼容旧版本：把未明确选择“仅实测”的图鉴外记录补进扩展图鉴。"""
    changed = False
    rows = custom_rows
    for observation in observations:
        name = observation.get("name", "")
        if observation.get("catalog_deleted") or observation.get("catalog_opt_out"):
            continue
        if not display_partner_name(name) or catalog_contains_partner(builtin_catalog, name):
            continue
        rows, _created, updated = upsert_custom_partner(rows, name=name, race=observation.get("race", ""))
        changed = changed or updated
    return rows, changed


def _normalize_observation_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """兼容旧版本的记录结构。

    - 旧版误写的“黄”品质统一转为“橙”；
    - 用户曾手动存入、但现在已纳入内测的蓝心/绿心定标记录会迁为内测，避免重复显示。
    """
    normalized: list[dict[str, Any]] = []
    changed = False
    seed_keys = {
        (
            display_partner_name(item.get("name", "")), str(item.get("race", "")), str(item.get("quality", "")),
            int(item.get("level", 0)), int(item.get("hp", 0)), int(item.get("atk", 0)), int(item.get("spd", 0)),
        )
        for item in SEED_OBSERVATIONS
        if str(item.get("quality", "")) in {"蓝", "绿"}
    }
    for raw in rows:
        if not isinstance(raw, dict):
            changed = True
            continue
        row = dict(raw)
        quality = QUALITY_ALIASES.get(str(row.get("quality", "")).strip(), str(row.get("quality", "")).strip())
        if row.get("quality") != quality:
            row["quality"] = quality
            changed = True
        try:
            key = (
                display_partner_name(row.get("name", "")), str(row.get("race", "")), str(row.get("quality", "")),
                int(row.get("level", 0)), int(row.get("hp", 0)), int(row.get("atk", 0)), int(row.get("spd", 0)),
            )
        except (TypeError, ValueError):
            key = None
        if key in seed_keys:
            # 已确认的蓝/绿定标样本已写入 constants.SEED_OBSERVATIONS，显示为“内测”。
            changed = True
            continue
        normalized.append(row)
    return normalized, changed


def load_user_observations() -> list[dict[str, Any]]:
    if not USER_OBSERVATIONS_PATH.exists():
        return []
    try:
        with USER_OBSERVATIONS_PATH.open("r", encoding="utf-8") as file:
            value = json.load(file)
        rows = value if isinstance(value, list) else []
        rows = [row for row in rows if isinstance(row, dict)]
        normalized, changed = _normalize_observation_rows(rows)
        if changed:
            save_user_observations(normalized)
        return normalized
    except (OSError, json.JSONDecodeError):
        return []


def save_user_observations(rows: list[dict[str, Any]]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with USER_OBSERVATIONS_PATH.open("w", encoding="utf-8") as file:
        json.dump(rows, file, ensure_ascii=False, indent=2)


def _instance_prefix_for_partner(name: object, fallback: str = "ID") -> str:
    """用伙伴纯名称生成稳定的个体 ID 前缀，例如“鬼磷火”→“GLH”。"""
    initials = compact_text(pinyin_initials(display_partner_name(name))).upper()
    initials = re.sub(r"[^A-Z0-9]", "", initials)
    return initials or fallback


def allocate_instance_id(
    rows: list[dict[str, Any]],
    name: object | None = None,
    *,
    prefix: str | None = None,
) -> str:
    """生成下一个个体 ID。

    传入伙伴名称时，使用“拼音首字母 + 两位顺序”，如 ``GLH-03``；
    不传名称时保留旧版兼容行为，生成 ``ID-0001``。顺序只在同名伙伴内递增，
    因而两只同名伙伴可区分，且同一只跨等级/进化可持续复用同一 ID。
    """
    partner_key = _partner_key(name) if name is not None else ""
    resolved_prefix = (prefix or (_instance_prefix_for_partner(name) if partner_key else "ID")).upper()
    maximum = 0
    pattern = re.compile(rf"^{re.escape(resolved_prefix)}-(\d+)$", re.IGNORECASE)
    for row in rows:
        if partner_key and _partner_key(row.get("name", "")) != partner_key:
            continue
        match = pattern.match(str(row.get("instance_id", "")).strip())
        if match:
            maximum = max(maximum, int(match.group(1)))
    width = 2 if partner_key else 4
    return f"{resolved_prefix}-{maximum + 1:0{width}d}"


def instance_ids_for_partner(rows: list[dict[str, Any]], name: object) -> list[str]:
    """返回同名伙伴的已有个体 ID，供跨等级续录时直接选择。"""
    target = _partner_key(name)
    result: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if _partner_key(row.get("name", "")) != target:
            continue
        instance_id = str(row.get("instance_id", "")).strip()
        if instance_id and instance_id not in seen:
            result.append(instance_id)
            seen.add(instance_id)

    def sort_key(value: str) -> tuple[str, int, str]:
        match = re.match(r"^(.+?)-(\d+)$", value)
        if match:
            return (match.group(1).upper(), int(match.group(2)), value)
        return (value.upper(), 10**9, value)

    return sorted(result, key=sort_key)


def load_quality_calibrations() -> dict[str, dict[str, Any]]:
    """读取品质校准中用户明确保存的最新估算值。

    仅接受 v3.4 起由“品质校准 → 保存估算”写入、且带有
    ``source=latest_estimate`` 标记的数据。这样旧版本遗留的 0.8499 等历史
    估算不会覆盖当前蓝心 0.8500 的内置基准；使用者重新估算并保存后才会生效。
    """
    if not QUALITY_CALIBRATION_PATH.exists():
        return {}
    try:
        with QUALITY_CALIBRATION_PATH.open("r", encoding="utf-8") as file:
            value = json.load(file)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(value, dict):
        return {}

    result: dict[str, dict[str, Any]] = {}
    for raw_quality, raw_row in value.items():
        quality = QUALITY_ALIASES.get(str(raw_quality).strip(), str(raw_quality).strip())
        if not isinstance(raw_row, dict) or raw_row.get("source") != "latest_estimate":
            continue
        try:
            multiplier = float(raw_row.get("multiplier"))
        except (TypeError, ValueError):
            continue
        if 0 < multiplier <= 2.0:
            result[quality] = dict(raw_row)
            result[quality]["multiplier"] = multiplier
    return result


def save_quality_calibrations(rows: dict[str, dict[str, Any]]) -> None:
    """保存由品质校准页明确采用的最新成长倍率。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with QUALITY_CALIBRATION_PATH.open("w", encoding="utf-8") as file:
        json.dump(rows, file, ensure_ascii=False, indent=2)

def update_custom_partner(
    rows: list[dict[str, Any]],
    *,
    name: object,
    partner_id: object,
    scene: object,
    race: object,
    level: object,
    category: object,
    mark: object,
    note: object,
    initials: object | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """更新本地扩展图鉴的一条资料；编辑允许清空字段。"""
    pure_name = display_partner_name(name)
    if not pure_name:
        raise ValueError("伙伴名称不能为空。")
    values = _editable_values(
        partner_id=partner_id, scene=scene, race=race, level=level,
        category=category, mark=mark, note=note, source="custom",
    )
    if initials is not None:
        values["initials"] = compact_text(initials)
    for row in rows:
        if not _same_partner_name(row.get("name", ""), pure_name):
            continue
        changed = False
        if row.get("name") != pure_name:
            row["name"] = pure_name
            changed = True
        for key, value in values.items():
            if row.get(key, "") != value:
                row[key] = value
                changed = True
        return rows, changed
    raise KeyError(f"本地扩展图鉴未找到“{pure_name}”。")
