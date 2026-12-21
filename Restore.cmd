@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
call Install.cmd Restore
set "result=%errorlevel%"
popd
exit /b %result%
