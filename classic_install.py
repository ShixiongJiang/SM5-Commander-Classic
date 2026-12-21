"""Install a clean copy beside the user's own copy of SM5, or open that copy."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
EXE = "SM5_WIN.exe"
TITLE = "SM5 军令 · Classic"
PACKAGE = (
    "README.md", "Install.cmd", "Play.cmd", "Editor.cmd", "Restore.cmd",
    "classic_install.py", "classic_setup.py", "launch.pyw", "more-models.on",
    "Backups/before-battle-editor/scenarios/sha256.json",
)
FOLDERS = ("Deployments", "assets", "src", "docs")


def copy_package(target):
    # Exclude local game data, restore journals, saves and session files.
    for item in PACKAGE:
        path = target / item
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / item, path)
    for folder in FOLDERS:
        for src in (HERE / folder).rglob("*"):
            if not src.is_file() or "__pycache__" in src.parts:
                continue
            if folder == "src" and src.suffix not in (".py", ".pyw"):
                continue
            if folder == "Deployments" and (src.suffix != ".json" or src.name.startswith("active-")):
                continue
            path = target / src.relative_to(HERE)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, path)


def setup(folder, option):
    command = [sys.executable, "-E", "-X", "utf8", "-B", str(folder / "classic_setup.py"), option]
    if subprocess.run(command, cwd=folder).returncode:
        raise RuntimeError("操作失败，请查看命令窗口。\nSee the console for details.")


def install(game):
    if not all((game / p).is_file() for p in (EXE, "LINKDATA_T.BIN", "LINKDATA_T.IDX")):
        raise ValueError("请选择包含繁体版游戏和数据文件的目录。\nSelect the Traditional Chinese game folder.")
    target = game / "CommanderMod"
    if HERE == game:
        raise ValueError("请先解压到游戏目录以外的独立文件夹。\nExtract into a separate folder first.")
    if HERE.parent == game:
        # Running the installer from an already extracted installation.
        if target.exists() and target != HERE:
            raise FileExistsError(f"已有模组，未覆盖。Existing installation preserved.\n{target}")
        setup(HERE, "--check")
        return HERE
    if target.exists():
        raise FileExistsError(
            f"已有模组，未覆盖。请先还原并备份旧版。\nExisting installation preserved. "
            f"Restore and back it up first.\n{target}"
        )
    # Place only a complete, verified copy in CommanderMod. Windows rename
    # refuses to replace a directory even if a second installer races us.
    with TemporaryDirectory(prefix="SM5-Check-", dir=game) as tmp:
        staged = Path(tmp)
        copy_package(staged)
        setup(staged, "--check")
        staged.rename(target)
    return target


def launch(editor):
    if not (HERE.parent / EXE).is_file() or not (HERE / "YellowTurbans.command").is_file():
        raise RuntimeError("请先运行 Install.cmd，再从安装目录启动。\nRun Install.cmd and start from the installed folder.")
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise RuntimeError("缺少 pythonw.exe，请修复 Python 安装。\nRepair your Python installation.")
    args = [str(pythonw), "-E", "-X", "utf8", "-B", str(HERE / "launch.pyw")]
    if editor:
        args.append("--edit")
    subprocess.Popen(args, cwd=HERE.parent, creationflags=subprocess.CREATE_NO_WINDOW)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "play", "editor", "restore"))
    parser.add_argument("--game", type=Path, help="Noninteractive install into this game folder")
    args = parser.parse_args()
    if args.game and args.action != "install":
        parser.error("--game is only available for install")
    if args.action in ("editor", "play"):
        launch(args.action == "editor")
        return
    if args.game:
        sys.stdout.reconfigure(errors="backslashreplace")
        print(install(args.game.resolve()))
        return
    import tkinter as tk
    from tkinter import filedialog, messagebox
    root = tk.Tk()
    root.withdraw()
    try:
        if args.action == "restore":
            if not (HERE.parent / EXE).is_file():
                raise ValueError("请从已安装的模组目录运行。\nRun Restore.cmd from the installed folder.")
            setup(HERE, "--restore")
            messagebox.showinfo(TITLE, "还原检查完成。\nRestore check complete.", parent=root)
            return
        game = HERE.parent
        if not (game / EXE).is_file():
            chosen = filedialog.askopenfilename(
                parent=root, title="请先关闭游戏，再选择 SM5_WIN.exe · Choose the game executable",
                filetypes=[("SM5", EXE)]
            )
            if not chosen:
                return
            path = Path(chosen).resolve()
            if path.name.lower() != EXE.lower():
                raise ValueError("请选择 SM5_WIN.exe。\nSelect SM5_WIN.exe.")
            game = path.parent
        folder = install(game)
        messagebox.showinfo(
            TITLE, f"安装检查完成，今后请从这里启动。\nUse this folder to play.\n\n{folder}\n\n"
                   "Play.cmd    启动游戏 · Play\nEditor.cmd    战前编辑 · Editor",
            parent=root
        )
        os.startfile(str(folder))
    finally:
        root.destroy()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"SM5 Classic\n{exc}", file=sys.stderr)
        sys.exit(1)
