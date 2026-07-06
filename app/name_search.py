"""纯名称显示、汉字检索与拼音首字母检索。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from app.name_initials import CATALOG_NAME_INITIALS

_TRAILING_NOTE_RE = re.compile(r"\s*[（(][^（）()]*[）)]\s*$")

# GB2312 区位码首字母边界。这里用于“用户扩展”伙伴的动态首字母生成，
# 因此不能只依赖内置图鉴的手工映射。
# 注意：J 之后 K/L/... 的边界必须完整保留；旧版从 K 开始错位，导致
# “炼”“续”等新增名称会被算错首字母。
_INITIAL_BOUNDARIES: tuple[tuple[int, str], ...] = (
    (-20319, "a"), (-20284, "b"), (-19776, "c"), (-19218, "d"),
    (-18710, "e"), (-18526, "f"), (-18239, "g"), (-17922, "h"),
    (-17417, "j"), (-16474, "k"), (-16213, "l"), (-15641, "m"),
    (-15166, "n"), (-14923, "o"), (-14915, "p"), (-14631, "q"),
    (-14150, "r"), (-14091, "s"), (-13319, "t"), (-12839, "w"),
    (-12557, "x"), (-11848, "y"), (-11056, "z"),
)


@dataclass(frozen=True)
class PartnerNameOption:
    name: str
    race: str
    initials: str
    aliases: tuple[str, ...] = ()
    extra_initials: tuple[str, ...] = ()


def display_partner_name(value: object) -> str:
    """界面统一仅显示伙伴本名，去掉末尾括号中的地点/时段备注。"""
    name = str(value or "").strip()
    while True:
        cleaned = _TRAILING_NOTE_RE.sub("", name).strip()
        if cleaned == name:
            return cleaned
        name = cleaned


def compact_text(value: object) -> str:
    text = str(value or "").strip().lower().replace("　", " ")
    text = text.replace("（", "").replace("）", "").replace("(", "").replace(")", "")
    return "".join(text.split())


def chinese_initial(character: str) -> str:
    """返回一个汉字的拼音首字母。

    内置名字优先走 ``CATALOG_NAME_INITIALS``；新伙伴则按 GB2312 首字母
    边界动态计算。无法编码的字符（英文、数字、少见符号）原样转小写，便于
    名称里含 A/B/数字时也能参与检索。
    """
    if not character:
        return ""
    try:
        encoded = character.encode("gb2312")
    except UnicodeEncodeError:
        return character.lower()
    if len(encoded) == 1:
        return character.lower()
    code = encoded[0] * 256 + encoded[1] - 65536
    answer = ""
    for lower_bound, letter in _INITIAL_BOUNDARIES:
        if code >= lower_bound:
            answer = letter
        else:
            break
    return answer or character.lower()


def pinyin_initials(value: object) -> str:
    """生成纯名称的拼音首字母。

    图鉴里的已校对名称使用内置映射；用户扩展名称使用动态计算，修复新增伙伴
    无法按首字母检索的问题。
    """
    raw = str(value or "").strip()
    if raw in CATALOG_NAME_INITIALS:
        return CATALOG_NAME_INITIALS[raw]
    name = display_partner_name(raw)
    if name in CATALOG_NAME_INITIALS:
        return CATALOG_NAME_INITIALS[name]
    return "".join(chinese_initial(char) for char in name if not char.isspace())


def build_partner_name_options(partners: Iterable[dict[str, Any]]) -> list[PartnerNameOption]:
    """同名同种族只保留一个选项，并为每个名称生成首字母索引。

    用户扩展伙伴默认按名称动态生成首字母。历史数据中若保留了旧版的
    ``initials`` 字段，仍兼容读取为附加检索别名，但当前编辑界面不再要求填写。
    """
    grouped: dict[tuple[str, str], dict[str, set[str]]] = {}
    for row in partners:
        raw = str(row.get("name", "")).strip()
        name = display_partner_name(raw)
        race = str(row.get("race", "")).strip()
        if not name:
            continue
        group = grouped.setdefault((name, race), {"aliases": set(), "initials": set()})
        group["aliases"].add(raw)
        manual = compact_text(row.get("initials", ""))
        if manual:
            group["initials"].add(manual)

    options: list[PartnerNameOption] = []
    for (name, race), data in grouped.items():
        generated = pinyin_initials(name)
        extras = tuple(sorted(value for value in data["initials"] if value and value != generated))
        options.append(
            PartnerNameOption(
                name=name,
                race=race,
                initials=generated,
                aliases=tuple(sorted(data["aliases"])),
                extra_initials=extras,
            )
        )
    return sorted(options, key=lambda row: (row.name, row.race))


def option_matches(option: PartnerNameOption, query: str) -> bool:
    key = compact_text(query)
    if not key:
        return True
    searchable = compact_text(" ".join((option.name, option.race, *option.aliases)))
    initial_forms = (option.initials, *option.extra_initials)
    return key in searchable or any(key in compact_text(value) for value in initial_forms)


def row_matches(row: dict[str, Any], query: str) -> bool:
    key = compact_text(query)
    if not key:
        return True
    raw_name = str(row.get("name", ""))
    pure_name = display_partner_name(raw_name)
    searchable = compact_text(" ".join([
        raw_name, pure_name, str(row.get("id", "")), str(row.get("scene", "")),
        str(row.get("race", "")), str(row.get("level", "")), str(row.get("category", "")),
    ]))
    manual = compact_text(row.get("initials", ""))
    return (
        key in searchable
        or key in compact_text(pinyin_initials(pure_name))
        or (manual and key in manual)
    )
