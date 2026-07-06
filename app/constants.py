"""稳定的规则、内测样本和界面常量。"""

from __future__ import annotations

APP_TITLE = "幻唐志·小伙伴助手"
BUILD_ID = "v3.4.4｜发布路径与图鉴修正"

# 已由鬼磷火②、赤炼蛇两组橙心→紫心实测共同支持的固定基础值。
BASE_STATS: dict[str, float] = {
    "hp": 100.0,
    "atk": 40.0,
    "spd": 20.0,
}

STAT_LABELS: dict[str, str] = {
    "hp": "气血",
    "atk": "攻击",
    "spd": "速度",
}

# 品质从高到低排列。旧版本曾把橙心误写为“黄心”，读取旧记录时会自动兼容。
QUALITY_LABELS: dict[str, str] = {
    "紫": "紫心",
    "橙": "橙心",
    "蓝": "蓝心",
    "绿": "绿心",
}
QUALITY_ALIASES: dict[str, str] = {
    # 面板下拉框内部统一使用单字：紫 / 橙 / 蓝 / 绿。
    # 结果表、实测记录等展示处会使用“紫心 / 橙心 …”，回填时也必须转换回单字。
    "紫": "紫", "紫心": "紫",
    "橙": "橙", "橙心": "橙",
    "黄": "橙", "黄心": "橙",  # 兼容旧版本误写的黄心
    "蓝": "蓝", "蓝心": "蓝",
    "绿": "绿", "绿心": "绿",
}

# 内置基准倍率：橙心 1.0000、紫心 1.1000、蓝心 0.8500、绿心 0.7000。
# 蓝心由小武士、楚焰鼠的连续内测确认；绿心由黄色小松鼠、金花鼠、金色腾云兽的
# 有效内测确认。品质校准页仍会用内测＋实测重新估算；使用者点“保存估算”后，
# 最新估算值会写入 quality_calibration.json，并覆盖对应品质的内置基准。
QUALITY_MULTIPLIERS: dict[str, float] = {
    "橙": 1.0,
    "紫": 1.1,
    "蓝": 0.85,
    "绿": 0.7,
}
QUALITY_ORDER = ["紫", "橙", "蓝", "绿"]
# 四种品质均可在“品质校准”中重新估算并保存最新成长倍率。
CALIBRATABLE_QUALITIES: tuple[str, ...] = ("紫", "橙", "蓝", "绿")

# 每个组合从血量 H、攻击 P、速度 S 的高/中/低档中各取一个。
# 种族决定成长表；组合决定同一种族个体所处的三维成长档位。
PATTERNS: tuple[tuple[str, str, str, str, str], ...] = (
    ("H+ / P / S-", "high", "mid", "low", "血高、攻中、速低"),
    ("H+ / P- / S", "high", "low", "mid", "血高、攻低、速中"),
    ("H / P+ / S-", "mid", "high", "low", "血中、攻高、速低"),
    ("H / P- / S+", "mid", "low", "high", "血中、攻低、速高"),
    ("H- / P+ / S", "low", "high", "mid", "血低、攻高、速中"),
    ("H- / P / S+", "low", "mid", "high", "血低、攻中、速高"),
)
PATTERN_MAP = {row[0]: row for row in PATTERNS}

# 内测：只用于验证公式、展示记录与品质校准。它们不会被“保存实测”覆盖或删除。
# instance_id 用于把同名伙伴的跨等级/进化记录归到同一只个体。
SEED_OBSERVATIONS = [
    {"name": "鬼磷火", "instance_id": "GLH-01", "race": "火", "quality": "橙", "pattern": "H+ / P- / S", "level": 21, "hp": 1360, "atk": 319, "spd": 211, "note": "鬼磷火个体 A；用户实测"},
    {"name": "鬼磷火", "instance_id": "GLH-01", "race": "火", "quality": "橙", "pattern": "H+ / P- / S", "level": 22, "hp": 1420, "atk": 332, "spd": 220, "note": "鬼磷火个体 A；用户实测"},
    {"name": "鬼磷火", "instance_id": "GLH-01", "race": "火", "quality": "橙", "pattern": "H+ / P- / S", "level": 23, "hp": 1480, "atk": 346, "spd": 229, "note": "鬼磷火个体 A；攻击与模型差 +1"},
    {"name": "鬼磷火", "instance_id": "GLH-01", "race": "火", "quality": "橙", "pattern": "H+ / P- / S", "level": 24, "hp": 1540, "atk": 359, "spd": 238, "note": "鬼磷火个体 A；用户实测"},
    {"name": "鬼磷火", "instance_id": "GLH-01", "race": "火", "quality": "橙", "pattern": "H+ / P- / S", "level": 25, "hp": 1600, "atk": 372, "spd": 247, "note": "鬼磷火个体 A；用户实测"},
    {"name": "鬼磷火", "instance_id": "GLH-02", "race": "火", "quality": "橙", "pattern": "H+ / P / S-", "level": 22, "hp": 1420, "atk": 348, "spd": 209, "note": "鬼磷火个体 B；用户实测"},
    {"name": "鬼磷火", "instance_id": "GLH-02", "race": "火", "quality": "橙", "pattern": "H+ / P / S-", "level": 25, "hp": 1600, "atk": 390, "spd": 235, "note": "鬼磷火个体 B；用户实测"},
    {"name": "鬼磷火", "instance_id": "GLH-02", "race": "火", "quality": "紫", "pattern": "H+ / P / S-", "level": 25, "hp": 1750, "atk": 425, "spd": 256, "note": "鬼磷火个体 B 进化后；成长组合保持不变"},
    {"name": "赤炼蛇", "instance_id": "CLS-01", "race": "雷", "quality": "橙", "pattern": "H- / P+ / S", "level": 25, "hp": 1390, "atk": 357, "spd": 295, "note": "用户提供内测"},
    {"name": "赤炼蛇", "instance_id": "CLS-01", "race": "雷", "quality": "紫", "pattern": "H- / P+ / S", "level": 25, "hp": 1519, "atk": 389, "spd": 322, "note": "用户提供内测"},
    # 用户提供的蓝心跨等级数据：转为内测，并已固定蓝心倍率为 0.8500。
    {"name": "小武士", "instance_id": "XWS-01", "race": "雷", "quality": "蓝", "pattern": "H- / P / S+", "level": 1, "hp": 143, "atk": 50, "spd": 29, "note": "用户提供内测；蓝心定标样本"},
    {"name": "小武士", "instance_id": "XWS-01", "race": "雷", "quality": "蓝", "pattern": "H- / P / S+", "level": 5, "hp": 319, "atk": 91, "spd": 69, "note": "用户提供内测；蓝心定标样本"},
    {"name": "小武士", "instance_id": "XWS-01", "race": "雷", "quality": "蓝", "pattern": "H- / P / S+", "level": 7, "hp": 407, "atk": 111, "spd": 89, "note": "用户提供内测；蓝心定标样本"},
    {"name": "楚焰鼠", "instance_id": "CYS-01", "race": "火", "quality": "蓝", "pattern": "H- / P / S+", "level": 1, "hp": 146, "atk": 51, "spd": 28, "note": "用户提供内测；蓝心定标样本"},
    {"name": "楚焰鼠", "instance_id": "CYS-01", "race": "火", "quality": "蓝", "pattern": "H- / P / S+", "level": 5, "hp": 332, "atk": 99, "spd": 60, "note": "用户提供内测；蓝心定标样本"},
    {"name": "楚焰鼠", "instance_id": "CYS-01", "race": "火", "quality": "蓝", "pattern": "H- / P / S+", "level": 7, "hp": 424, "atk": 123, "spd": 76, "note": "用户提供内测；蓝心定标样本"},
    # 用户提供的绿心跨等级数据：其中 6 条与倍率 0.7000 完全吻合，转为内测并固定绿心倍率。
    {"name": "黄色小松鼠", "instance_id": "HXSS-01", "race": "火", "quality": "绿", "pattern": "H+ / P / S-", "level": 1, "hp": 142, "atk": 49, "spd": 26, "note": "用户提供内测；绿心定标样本"},
    {"name": "黄色小松鼠", "instance_id": "HXSS-01", "race": "火", "quality": "绿", "pattern": "H+ / P / S-", "level": 5, "hp": 310, "atk": 89, "spd": 50, "note": "用户提供内测；绿心定标样本"},
    {"name": "金花鼠", "instance_id": "JHS-01", "race": "雷", "quality": "绿", "pattern": "H- / P+ / S", "level": 1, "hp": 136, "atk": 48, "spd": 27, "note": "用户提供内测；绿心定标样本"},
    {"name": "金花鼠", "instance_id": "JHS-01", "race": "雷", "quality": "绿", "pattern": "H- / P+ / S", "level": 5, "hp": 280, "atk": 84, "spd": 58, "note": "用户提供内测；绿心定标样本"},
    {"name": "金花鼠", "instance_id": "JHS-01", "race": "雷", "quality": "绿", "pattern": "H- / P+ / S", "level": 7, "hp": 352, "atk": 102, "spd": 73, "note": "用户提供内测；绿心定标样本"},
    {"name": "金色腾云兽", "instance_id": "JSTYS-01", "race": "羽", "quality": "绿", "pattern": "H- / P+ / S", "level": 7, "hp": 367, "atk": 96, "spd": 76, "note": "用户提供内测；绿心定标样本"},
]
