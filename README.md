# SM5 Commander Classic

《真·三國無雙 5》繁体中文 PC 版的战场指挥模组。包含 45 个剧本、战前编辑器、F6 军令面板、计策、武将个性和战报。电脑使用经典版的规则指挥逻辑，无需模型或 GPU 推理。

**[下载 Windows 64 位版 · SM5-Commander-Classic.exe](https://github.com/sj-0330/SM5-Commander-Classic/releases/download/v1.1.5/SM5-Commander-Classic.exe)**

[English setup](#english-setup) · [军令说明](docs/軍令說明.md) · [个性说明](docs/個性說明.md) · [战役军师](docs/戰役軍師.md)

### 经典版 1.1.5

- 首次启动默认最多同屏 **300 人**。实际人数取决于附近部队和游戏加载情况，战场编队总数不变。
- 想改回 150 人，先关闭游戏，打开 `CommanderClassic/Editor.cmd`，进入「戰前編輯 → 玩家部隊 → 主角設定 → 同屏人數上限」，点 **150 人**。选项自动保存，重新启动游戏生效。选 **300 人** 可重新启用扩展。
- 扩展模式异常退出后，下次启动自动回退到 150 人。若在密集战场出现卡顿或不稳定，也可选择 150 人。
- 武将可更早起手，目标倒下或离开攻击范围后可转向附近敌人继续连击。修正关羽等武将轻攻击经常只打一下的问题，改进攻城登梯和城墙接敌。
- 保留经典版规则指挥，不含学习模型。

### 经典版 1.1.4

- 主角按所选武将的四维、个性、战法和周围部队计算攻防与体力。体力条按实际体力上限显示。在「戰前編輯 → 玩家部隊 → 主角設定」可分别设置移动加速、跳跃增强、受伤与敌军锁定。
- 更新 45 个剧本的部署、据点守军和武将效果。军师智力差会影响全军施计成功率。
- 「突擊準備」花费 1 军令，「突擊」再花费 0.5 军令。「火計準備」和「落石準備」各花费 1 策略点。

### 经典版 1.1.3

- 「視同一般武將」让敌人在近战和行军接敌时按距离、通路和视野选择目标。主角靠近友军后仍可被选中，击中敌人后也没有额外的锁定时间。原「優先友軍」设置自动转为此模式。
- 打开「戰前編輯 → 玩家部隊」，可给主角添加士兵、普通副将或具名副将。保存剧本后重新启动游戏。部队随行作战，在友方据点按正常规则补兵。
- 在「玩家部隊 → 主角設定」分别选择敌军锁定方式和主角是否受伤。经典版默认「視同一般武將」和「正常受傷」。选择后自动保存，下一场单人战斗起对所有剧本生效，随军仍正常受伤。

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

**從 1.1.0 至 1.1.4 更新**　先關閉遊戲與舊啟動器，再雙擊新版 EXE。程式會更新未修改的舊版檔案及劇本。個人編輯過或已移除的劇本會保持原狀。替換前的檔案會備份至 CommanderClassic 下的 Classic-before-1.1.5-… 資料夾。若曾自行修改程式碼，請先備份，啟動器不會覆蓋未識別的程式。

**已有 1.0 版**　请先退出旧版并完成还原。新版使用单独的 `CommanderClassic` 文件夹，保留旧版 `CommanderMod`，不会自动迁移个人编辑。不要同时运行两个版本。

## 游戏内操作

| 按键 | 功能 |
| --- | --- |
| F6 | 打开我军指挥面板，选择武将、军令或计策，再指定目标 |
| F7 | 人机模式查看敌军，双人模式指挥另一方 |
| F8 | 切换主角加速和跳跃增强，不影响受伤与锁定设置 |

启动器会临时调整本机游戏资料中的剧本、外观索引和补字。模组在运行时读写本机游戏进程。请在单机环境使用。退出游戏后等启动器完成还原，再启动原版或移动文件。

## 还原与排错

- **异常退出或卸载**　关闭游戏，在已安装的 `CommanderClassic` 中运行 `Restore.cmd`。还原成功后即可启动原版。卸载前备份 `Deployments` 中的个人编辑和 `BattleReports` 中的战报，再移走模组目录。
- **版本不符**　只支持通过校验的繁体中文版。请检查是否装有其他修改游戏数据的模组。请勿跳过校验或从其他玩家处复制备份。
- **没有面板**　确认从 Classic 启动器或已安装的 `Play.cmd` 启动，进入战场后按 F6。游戏与模组应使用相同权限。错误记录位于 `CommanderClassic/last-session.log`。

## English setup

**v1.1.5** starts with a limit of **300 on-screen characters** on fresh installs. To switch, close SM5, open `CommanderClassic/Editor.cmd`, go to **戰前編輯 → 玩家部隊 → 主角設定 → 同屏人數上限**, select **150 人** or **300 人**, then relaunch. After an abnormal exit in expanded mode the next launch falls back to 150. You can re-enable 300 from the same screen. The battlefield formation limit is unchanged.

Officers can attack from farther away and continue light combos against nearby targets. Siege and wall combat have also been updated. Computer armies use the Classic rule-based commander. No learned models are included.

Open **戰前編輯 → 玩家部隊** to attach soldiers and regular or named deputies to the player. Save your scenario and relaunch. They follow you, fight and take damage normally. Friendly bases share their regular reinforcement quota with your troops. Avoid selecting a deputy or a hero flagged by the editor as your playable character.

Open **主角設定** in the same tab to set enemy targeting and player damage separately. Choices save immediately for all scenarios starting with your next single-player battle. Classic defaults to normal damage and **視同一般武將**. Each enemy compares nearby reachable opponents from its own position. Marching enemies apply the same sight, contact and pursuit rules to you as to allied officers. The game keeps active locks and explicit orders. The old ally preference automatically migrates to this mode. You can also choose original targeting or have enemies skip you during target searches.

Guandu 208 has revised deployments and awards Cao Cao up to 400 morale for taking Wuchao. At Fan Castle 231, losing control of the north exit pauses progress toward the flood. The update also improves gate combat, retreat routing, base recovery and the timing of charges and traps.

**[Download the Windows EXE](https://github.com/sj-0330/SM5-Commander-Classic/releases/download/v1.1.5/SM5-Commander-Classic.exe)** for Windows 10 or 11 x64. This release bundles its own runtime. No Python installation, ZIP extraction or package manager is needed. The GitHub source archives are for developers.

1. Close the game and back up your saves. You need a writable installation of the supported Traditional Chinese PC edition.
2. Double-click **SM5-Commander-Classic.exe**. Choose **SM5_WIN.exe** the first time, or put the download next to it for automatic detection.
3. The launcher checks the game files, creates a **CommanderClassic** folder beside the game and starts the game. Use the same download each time. Hold Shift while opening it to pick a different game folder.

**F6** commands your army. **F7** inspects the opposing army in single-player. **F8** toggles the movement boost. The classic rule-based commander runs locally. The interface and reports use Traditional Chinese.

**Updating from 1.1.0 through 1.1.4**  Close the game and the old launcher, then run the new EXE. It updates recognized program files and unchanged scenarios. Edited or removed scenarios, player options and saves are preserved. Replaced files are backed up under CommanderClassic/Classic-before-1.1.5-…. The update stops if it finds an unrecognized change to a program file.

In the installed **CommanderClassic** folder, **Editor.cmd** opens the pre-battle editor and **Play.cmd** launches the game. Both use the bundled runtime. The launcher stores the game folder in `%LOCALAPPDATA%\SM5-Commander-Classic\game.txt`. Version 1.0 installations in `CommanderMod` stay separate. Restore the old version before using this one. Personal edits are not copied automatically.

The mod changes local game memory during play and temporarily stages scenario, model and font changes in the game archive. Wait for restoration after quitting. After a crash or before uninstalling, close the game and run **Restore.cmd** in **CommanderClassic**. Wait for confirmation before moving that folder. Keep your personal `Deployments` and `BattleReports` if needed.

The launcher accepts the game executable with SHA-256 `e4a2e2a1fdef3b6ea7244512c623691e671bc7f74a38b3f1d8bb327715eb6c74`. This is an unofficial offline mod. The original game is required.

### Building the executable

For developers with a clean checkout, run `py -3.13 packaging/build_exe.py` on 64-bit Windows with Git and the .NET Framework C# compiler. The script verifies pinned [CPython runtime and Tcl/Tk inputs](https://www.python.org/ftp/python/3.13.17/) and writes the executable to a separate `classic-build` directory beside the checkout. The installed runtime includes Python's LICENSE.txt and Tcl/Tk license.terms files. Use `SM5-Commander-Classic.exe --check --game "path to game folder"` to install and validate without launching a battle. This command creates local mod files and backups and leaves the game archive unchanged.
