# 幻唐志·小伙伴助手 v3.4.4

本地 Windows 桌面工具，用于伙伴图鉴查询、成长组合识别、品质成长推算、个体 ID 管理和实测数据校验。

## 功能概览

- **伙伴图鉴**：检索内置伙伴信息，并支持补充、修改或删除自定义图鉴条目。
- **成长推算**：根据伙伴、品质、等级和属性数据识别成长组合并推算结果。
- **结果记录**：结果较多时仅结果表内部出现滚动条；大屏不会出现无意义的整页滚动条。
- **实测记录**：保存实测数据，用于后续校验与修正图鉴信息。
- **数据持久化**：发布版与开发版均按程序既有的数据路径规则保存用户数据；发布构建脚本不会改动这部分逻辑。

## 开发运行

在项目根目录打开 PowerShell 或 PyCharm Terminal：

```powershell
python main.py
```

项目业务代码仅使用 Python 标准库。发布打包时需要额外安装 PyInstaller：

```powershell
python -m pip install pyinstaller
```

## 数据文件

`data/` 中的 JSON 是程序的数据文件：

- `catalog.json`：内置伙伴图鉴。
- `custom_catalog.json`：用户扩展图鉴。
- `user_observations.json`：实测记录。
- `builtin_overrides.json`：内置图鉴字段补充。
- `quality_calibration.json`：品质倍率校验结果。

请不要在打包脚本中手动移动这些文件。它们会随 `--add-data "data;data"` 正常进入发布版的 `_internal/data/`。

## Windows 发布打包

### 推荐方式：双击构建

直接双击项目根目录的：

```text
build_release.bat
```

这个 BAT 文件只含英文 ASCII 字符，避免 Windows `cmd` 因中文脚本编码异常而把乱码当成命令执行。构建完成或失败后，窗口都会停住显示结果。

### 终端方式

在项目根目录执行：

```powershell
python build_release.py
```

### 构建产物

成功后生成：

```text
disk/
├─ 幻唐志小伙伴助手/
│  ├─ 幻唐志小伙伴助手.exe
│  └─ _internal/
│     ├─ data/
│     ├─ assets/
│     └─ base_library.zip
└─ huantang_partner_tool.zip
```

- `disk/幻唐志小伙伴助手/`：可直接测试运行的 Windows 程序文件夹。
- `disk/huantang_partner_tool.zip`：用于发布的压缩包，内容是上面的整个程序文件夹，不是项目源码。
- `_internal/` 和其中的 `base_library.zip` 都是 PyInstaller 运行所需文件，**必须随 EXE 一起保留**，不能删除。

构建临时文件会使用系统临时目录，完成后自动清理；项目根目录不会留下 `build/`、`dist/`、`.pack/` 或 `.spec` 文件。

发布前请先在本机测试：

```text
disk/幻唐志小伙伴助手/幻唐志小伙伴助手.exe
```

至少检查图鉴、成长推算、结果记录、实测保存和重启后的数据保留是否正常。

详细步骤见 [`发布打包说明.md`](发布打包说明.md)。
