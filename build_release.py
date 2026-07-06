"""Build the Windows release and create a publishable ZIP package.

This script only controls the build/release output. It does not alter the
application's runtime code or data-path behavior.

Final output:
    disk/
    ├─ 幻唐志小伙伴助手/
    │  ├─ 幻唐志小伙伴助手.exe
    │  └─ _internal/
    └─ huantang_partner_tool.zip
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_NAME = "幻唐志小伙伴助手"
DISK_DIR = ROOT / "disk"
APP_DIR = DISK_DIR / APP_NAME
RELEASE_ZIP = DISK_DIR / "huantang_partner_tool.zip"


def fail(message: str) -> int:
    print(f"[ERROR] {message}")
    return 1


def require_file(path: Path) -> bool:
    if path.exists():
        return True
    print(f"[ERROR] Missing required path: {path}")
    return False


def build_release_zip(app_dir: Path, destination: Path) -> None:
    """Archive the packaged application folder, not the project source tree."""
    temporary_zip = destination.with_suffix(".zip.tmp")
    if temporary_zip.exists():
        temporary_zip.unlink()

    with zipfile.ZipFile(
        temporary_zip,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
    ) as archive:
        for item in sorted(app_dir.rglob("*")):
            if item.is_file():
                archive.write(item, item.relative_to(app_dir.parent))

    if destination.exists():
        destination.unlink()
    temporary_zip.replace(destination)


def main() -> int:
    main_py = ROOT / "main.py"
    data_dir = ROOT / "data"
    assets_dir = ROOT / "assets"
    icon_path = assets_dir / "favicon.ico"

    if not all(require_file(path) for path in (main_py, data_dir, assets_dir, icon_path)):
        return 1

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        return fail(
            "PyInstaller is not installed. Run: python -m pip install pyinstaller"
        )

    # Build in the operating system's temporary directory. This keeps the
    # project root clean: no build/, dist/, .pack/, or .spec file is retained.
    with tempfile.TemporaryDirectory(prefix="huantang_partner_tool_") as temp_dir_text:
        temp_dir = Path(temp_dir_text)
        staged_dist = temp_dir / "dist"
        staged_build = temp_dir / "build"
        staged_spec = temp_dir / "spec"

        command = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--windowed",
            "--onedir",
            "--name",
            APP_NAME,
            "--icon",
            str(icon_path.resolve()),
            "--add-data",
            f"{data_dir.resolve()}{os.pathsep}data",
            "--add-data",
            f"{assets_dir.resolve()}{os.pathsep}assets",
            "--distpath",
            str(staged_dist),
            "--workpath",
            str(staged_build),
            "--specpath",
            str(staged_spec),
            str(main_py.resolve()),
        ]

        print("[1/3] Building Windows application...")
        result = subprocess.run(command, cwd=ROOT)
        if result.returncode != 0:
            return fail("PyInstaller failed. Existing disk output was not changed.")

        staged_app = staged_dist / APP_NAME
        staged_exe = staged_app / f"{APP_NAME}.exe"
        if not staged_exe.is_file():
            return fail("PyInstaller completed, but the expected EXE was not found.")

        print("[2/3] Updating disk release folder...")
        if DISK_DIR.exists():
            shutil.rmtree(DISK_DIR)
        DISK_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staged_app, APP_DIR)

    # The archive is deliberately made from disk/APP_NAME only. It does not
    # contain the source project, virtual environment, test files, or disk/ itself.
    print("[3/3] Creating publish ZIP...")
    try:
        build_release_zip(APP_DIR, RELEASE_ZIP)
    except OSError as exc:
        return fail(f"Release folder was created, but ZIP creation failed: {exc}")

    print("[DONE] Application folder: disk/<application>")
    print("[DONE] Publish ZIP: disk/huantang_partner_tool.zip")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
