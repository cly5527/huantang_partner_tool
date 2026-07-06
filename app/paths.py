"""项目路径统一管理。

约定：
- 源码运行：所有 JSON 位于项目根目录 ``data/``。
- PyInstaller 发布运行：随程序发布的 ``data/`` 保持 PyInstaller 的默认资源位置
  （onedir 模式下通常为 ``_internal/data/``）；用户可写数据保存到
  ``%LOCALAPPDATA%/HuantangPartnerTool/data/``，避免修改安装包内部文件。

本模块只处理“程序从哪里读取/写入数据”，不决定 PyInstaller 的输出目录。
输出目录由构建脚本的 ``--distpath`` 控制。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
APP_DATA_FOLDER = "HuantangPartnerTool"


def is_frozen() -> bool:
    """当前是否运行在 PyInstaller 打包环境。"""
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """返回静态资源根目录。"""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return PROJECT_ROOT


def resource_path(*parts: str) -> Path:
    """返回打包资源路径；开发环境则返回项目内对应路径。"""
    return resource_root().joinpath(*parts)


def bundled_data_path(filename: str) -> Path:
    """返回随程序发布的 data/ 中某个静态 JSON 的路径。"""
    return resource_path("data", filename)


def writable_data_dir() -> Path:
    """返回用户可写数据目录，并确保该目录存在。"""
    if is_frozen():
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        data_dir = base / APP_DATA_FOLDER / "data"
    else:
        data_dir = PROJECT_ROOT / "data"

    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def user_data_path(filename: str, default_value: Any) -> Path:
    """返回用户可写 JSON 文件路径。

    发布版首次启动时，优先把打包进 data/ 的同名默认 JSON 复制到用户目录；
    若没有默认文件，则按 ``default_value`` 创建一个新的 UTF-8 JSON 文件。
    """
    destination = writable_data_dir() / filename
    if destination.exists():
        return destination

    bundled = bundled_data_path(filename)
    try:
        if bundled.exists():
            shutil.copy2(bundled, destination)
        else:
            with destination.open("w", encoding="utf-8") as file:
                json.dump(default_value, file, ensure_ascii=False, indent=2)
    except OSError:
        # 返回目标路径，让上层在真正读写时给出原始异常，避免静默写到其他位置。
        pass
    return destination
