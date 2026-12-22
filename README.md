# SM5 Commander Classic

《真·三國無雙 5》繁体中文 PC 版的战场指挥模组。包含 45 个剧本、战前编辑器、F6 军令面板、计策、武将个性和战报。电脑使用经典版的规则指挥逻辑，无需模型或 GPU 推理。

**[下载 Windows 64 位版 · SM5-Commander-Classic.exe](https://github.com/sj-0330/SM5-Commander-Classic/releases/download/v1.1.1/SM5-Commander-Classic.exe)**

[English setup](#english-setup) · [军令说明](docs/軍令說明.md) · [个性说明](docs/個性說明.md) · [战役军师](docs/戰役軍師.md)

**源码更新**　以下调整收录在当前源码中。上方的 v1.1.1 启动器仍为原版本。

- 官渡 208 调整双方兵力和粮道效果。曹军夺取乌巢触发剧情时获得 400 士气。
- 樊城 231 的水攻按累计驻守时间计算。敌将进入北口或我方武将全部离开时暂停计时，重新控制后续计。
- 改善城门附近接敌、撤退改道和据点恢复。电脑会预留突击所需的军令，并根据敌军到达时间判断是否布置火计和落石。

## 双击启动

1. 关闭游戏。下载上方的 **SM5-Commander-Classic.exe**。不需要安装 Python、下载 ZIP 或手动解压。
2. 双击运行。第一次选择自己安装的繁体中文 PC 版 **SM5_WIN.exe**。如果将下载的 EXE 放在游戏主程序旁边，启动器会自动找到游戏。
3. 启动器核对游戏文件，在游戏目录内建立 **CommanderClassic** 文件夹，随后自动启动游戏。以后双击同一个 EXE 即可。进入战场后按 **F6** 指挥我军。

需要 Windows 10 或 11 x64、受支持的原版游戏和可写的游戏目录。建议先备份游戏和存档。启动器自带独立运行环境，不修改系统 Python 或系统 PATH。仅在本机保存游戏位置。按住 Shift 再打开启动器可重新选择游戏。

| 其他操作 | 打开游戏目录里的 CommanderClassic 文件夹 |
| --- | --- |
| 修改剧本、武将或部队 | 双击 `Editor.cmd` |
| 没有保留下载的 EXE | 双击 `Play.cmd` |
| 异常退出后还原 | 关闭游戏，双击 `Restore.cmd`，等待完成提示 |

**從 1.1.0 更新**　先關閉遊戲與舊啟動器。雙擊 1.1.1 即可更新原版程式檔，保留已編輯的劇本和存檔。若曾改過程式碼，請先備份，啟動器不會覆蓋已修改的程式。

**已有 1.0 版**　请先退出旧版并完成还原。新版使用单独的 `CommanderClassic` 文件夹，保留旧版 `CommanderMod`，不会自动迁移个人编辑。不要同时运行两个版本。

## 游戏内操作

| 按键 | 功能 |
| --- | --- |
| F6 | 打开我军指挥面板，选择武将、军令或计策，再指定目标 |
| F7 | 人机模式查看敌军，双人模式指挥另一方 |
| F8 | 切换主角加速和跳跃增强。单人模式下主角的攻击防护仍会生效 |

启动器会临时调整本机游戏资料中的剧本、外观索引和补字。模组在运行时读写本机游戏进程。请在单机环境使用。退出游戏后等启动器完成还原，再启动原版或移动文件。

## 还原与排错

- **异常退出或卸载**　关闭游戏，在已安装的 `CommanderClassic` 中运行 `Restore.cmd`。还原成功后即可启动原版。卸载前备份 `Deployments` 中的个人编辑和 `BattleReports` 中的战报，再移走模组目录。
- **版本不符**　只支持通过校验的繁体中文版。请检查是否装有其他修改游戏数据的模组。请勿跳过校验或从其他玩家处复制备份。
- **没有面板**　确认从 Classic 启动器或已安装的 `Play.cmd` 启动，进入战场后按 F6。游戏与模组应使用相同权限。错误记录位于 `CommanderClassic/last-session.log`。

## English setup

The source contains changes made after the linked v1.1.1 release. Guandu 208 has revised deployments and awards Cao Cao up to 400 morale for taking Wuchao. At Fan Castle 231, losing control of the north exit pauses progress toward the flood. The update also improves gate combat, retreat routing, base recovery and the timing of charges and traps.

**[Download the Windows EXE](https://github.com/sj-0330/SM5-Commander-Classic/releases/download/v1.1.1/SM5-Commander-Classic.exe)** for Windows 10 or 11 x64. This release bundles its own runtime. No Python installation, ZIP extraction or package manager is needed. The GitHub source archives are for developers.

1. Close the game and back up your saves. You need a writable installation of the supported Traditional Chinese PC edition.
2. Double-click **SM5-Commander-Classic.exe**. Choose **SM5_WIN.exe** the first time, or put the download next to it for automatic detection.
3. The launcher checks the game files, creates a **CommanderClassic** folder beside the game and starts the game. Use the same download each time. Hold Shift while opening it to pick a different game folder.

**F6** commands your army. **F7** inspects the opposing army in single-player. **F8** toggles the movement boost. Single-player attack protection stays active. The classic rule-based commander runs locally. The interface and reports use Traditional Chinese.

**Updating from 1.1.0**  Close the game and the old launcher, then run the new EXE. It updates recognized program files and preserves edited deployments and saves. It stops if the program files have been customized.

In the installed **CommanderClassic** folder, **Editor.cmd** opens the pre-battle editor and **Play.cmd** launches the game. Both use the bundled runtime. The launcher stores the game folder in `%LOCALAPPDATA%\SM5-Commander-Classic\game.txt`. Version 1.0 installations in `CommanderMod` stay separate. Restore the old version before using this one. Personal edits are not copied automatically.

The mod changes local game memory during play and temporarily stages scenario, model and font changes in the game archive. Wait for restoration after quitting. After a crash or before uninstalling, close the game and run **Restore.cmd** in **CommanderClassic**. Wait for confirmation before moving that folder. Keep your personal `Deployments` and `BattleReports` if needed.

The launcher accepts the game executable with SHA-256 `e4a2e2a1fdef3b6ea7244512c623691e671bc7f74a38b3f1d8bb327715eb6c74`. This is an unofficial offline mod. The original game is required.

### Building the executable

For developers with a clean checkout, run `py -3.13 packaging/build_exe.py` on 64-bit Windows with Git and the .NET Framework C# compiler. The script verifies pinned [CPython runtime and Tcl/Tk inputs](https://www.python.org/ftp/python/3.13.17/) and writes the executable to a separate `classic-build` directory beside the checkout. The installed runtime includes Python's LICENSE.txt and Tcl/Tk license.terms files. Use `SM5-Commander-Classic.exe --check --game "path to game folder"` to install and validate without launching a battle. This command creates local mod files and backups and leaves the game archive unchanged.
