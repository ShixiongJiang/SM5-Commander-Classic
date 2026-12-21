@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
set "action=install"
if /i "%~1"=="play" set "action=play"
if /i "%~1"=="editor" set "action=editor"
if /i "%~1"=="restore" set "action=restore"

set "pytag="
if exist "%~dp0runtime\python.exe" (
    set "pyexe=%~dp0runtime\python.exe"
    set "TCL_LIBRARY=%~dp0runtime\tcl\tcl8.6"
    set "TK_LIBRARY=%~dp0runtime\tcl\tk8.6"
    if /i "%action%"=="install" set "action=play"
    goto check
)
set "pyexe=%LocalAppData%\Programs\Python\Python313\python.exe"
if exist "%pyexe%" goto check
set "pyexe=%ProgramFiles%\Python313\python.exe"
if exist "%pyexe%" goto check
set "pytag=-3.13"
for %%i in (py.exe) do set "pyexe=%%~$PATH:i"
if not defined pyexe goto missing

:check
"%pyexe%" %pytag% -I -B -c "import tkinter, sys; sys.exit(sys.version_info[:2] != (3, 13) or sys.maxsize < 2 ** 32)"
if errorlevel 1 goto missing
"%pyexe%" %pytag% -I -B "%~dp0classic_install.py" %action%
if errorlevel 1 goto failed
popd
exit /b 0

:missing
for /f "tokens=2 delims=:" %%i in ('chcp') do set "oldcp=%%i"
chcp 65001 >nul
echo 请安装 Python 3.13 Windows 64 位版，保留 Tcl/Tk 和 py 启动器，然后重试。
echo Install Python 3.13 for Windows ^(64-bit^) with Tcl/Tk and the py launcher.
echo https://www.python.org/downloads/windows/
if defined oldcp chcp %oldcp% >nul
:failed
pause
popd
exit /b 1
