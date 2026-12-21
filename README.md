# SM5 Commander Classic

《真·三國無雙 5》繁体中文 PC 版的战场指挥模组。包含 45 个剧本、战前编辑器、F6 军令面板、计策、武将个性和战报。电脑使用经典版的规则指挥逻辑，无需模型或 GPU 推理。

**[下载 Classic v1.0.0 ZIP](https://github.com/ShixiongJiang/SM5-Commander-Classic/archive/refs/tags/v1.0.0.zip)** · [English setup](#english-setup) · [军令说明](docs/軍令說明.md) · [个性说明](docs/個性說明.md) · [战役军师](docs/戰役軍師.md)

## 首次安装

1. 准备 Windows 64 位和自己安装的繁体中文版游戏。先退出游戏，备份存档和游戏数据。请使用有写入权限的游戏目录。
2. 安装 [Python 3.13 Windows 64 位版](https://www.python.org/downloads/windows/)，保留默认的 Tcl/Tk 和 Python Launcher 组件。无需安装其他 Python 包。
3. 将 ZIP **完整解压**到游戏目录以外的文件夹，双击 `Install.cmd`，选择游戏目录中的 `SM5_WIN.exe`。
4. 安装成功后会打开游戏目录里的 `CommanderMod` 文件夹。以后请从这里双击 **`Play.cmd`**，或用 **`Editor.cmd`** 编辑剧本并启动。可以为这两个文件创建桌面快捷方式。

安装器会核对 `SM5_WIN.exe`、`LINKDATA_T.IDX`、`LINKDATA_T.BIN` 和 45 个剧本。已有 `CommanderMod` 时会停止安装。请先用原有模组还原游戏并另行备份，避免合并目录。游戏、个人存档和自创武将均不随包分发。

## 游戏内操作

| 按键 | 功能 |
| --- | --- |
| F6 | 打开我军指挥面板，选择武将、军令或计策，再指定目标 |
| F7 | 人机模式查看敌军，双人模式指挥另一方 |
| F8 | 切换主角加速和跳跃增强。单人模式下主角的攻击防护仍会生效 |

启动器会临时调整本机游戏资料中的剧本、外观索引和补字。模组在运行时读写本机游戏进程。请在单机环境使用。退出游戏后等启动器完成还原，再启动原版或移动文件。

## 还原与排错

- **异常退出或卸载**　关闭游戏，在已安装的 `CommanderMod` 中运行 `Restore.cmd`。还原成功后即可启动原版。卸载前备份 `Deployments` 中的个人编辑和 `BattleReports` 中的战报，再移走模组目录。
- **版本不符**　只支持通过校验的繁体中文版。请检查是否装有其他修改游戏数据的模组。请勿跳过校验或从其他玩家处复制备份。
- **没有面板**　确认从已安装的 `Play.cmd` 启动，进入战场后按 F6。游戏与模组应使用相同权限。错误记录位于 `CommanderMod/last-session.log`。

## English setup

This fixed release uses the classic rule-based commander. It includes the 45 scenarios, pre-battle editor, orders, stratagems and battle reports. The game and mod interface use Traditional Chinese.

1. Close the game and back up your saves and game data. Use your own supported Traditional Chinese PC edition in a writable folder on 64-bit Windows.
2. Install [64-bit Python 3.13](https://www.python.org/downloads/windows/) with Tcl/Tk and the Python launcher. No pip packages are needed.
3. Extract the entire ZIP outside the game folder. Double-click **Install.cmd** and select **SM5_WIN.exe**. Installation checks the executable, archive and scenario records before preparing local backups. An existing CommanderMod folder is preserved.
4. Open **CommanderMod** beside the game executable. Use **Play.cmd** to play or **Editor.cmd** to edit deployments and launch. In battle, **F6** commands your army. **F7** inspects the opposing army in single-player. **F8** toggles the movement boost. Single-player attack protection remains active.

The mod changes local game memory during play and temporarily stages scenario, model and font changes in the game archive. Let the launcher restore the archive after quitting. After a crash or before uninstalling, close the game and run **Restore.cmd** from the installed folder. Wait for confirmation before moving the folder. Keep your own deployments and reports if you want to reuse them.

The installer accepts the game executable with SHA-256 `e4a2e2a1fdef3b6ea7244512c623691e671bc7f74a38b3f1d8bb327715eb6c74`. This is an unofficial offline mod. The original game is required.
