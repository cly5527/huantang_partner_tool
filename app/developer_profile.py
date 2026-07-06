"""开发者发行信息（不会提供给终端用户修改）。

发布给用户前，只在这里填写开发者署名、发布地址等信息；
程序只读取 assets/favicon.ico 作为 Windows 标题栏与任务栏图标。
不再读取 developer_logo.png，也不提供终端用户品牌修改入口。
"""

from __future__ import annotations


from app.paths import resource_path

# 开发者固定的程序窗口图标（ICO）。发布前自行放入 assets 目录。
DEVELOPER_APP_ICON_PATH = resource_path("assets", "favicon.ico")

# ===== 发布前由开发者自行修改 =====
DEVELOPER_NAME = "开发者名称"
DEVELOPER_TAGLINE = "伙伴图鉴 · 成长识别 · 实测校验"
RELEASE_VERSION = "v3.4.4"
RELEASE_DATE = "2026-07-04"
RELEASE_CHANNEL = "本地发行"
RELEASE_URL = ""  # 例如：https://github.com/你的账号/项目名/releases
PROJECT_DESCRIPTION = "面向《幻唐志》小伙伴资料检索、成长组合识别、个体ID实测校验与四品质倍率校验的本地工具。"


def has_developer_app_icon() -> bool:
    """是否存在开发者提供的 Windows 窗口/任务栏图标（ICO）。"""
    return DEVELOPER_APP_ICON_PATH.is_file()
