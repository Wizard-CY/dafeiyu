@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "updater=%~dp0tools\update_chat.py"
if exist "%~dp0update_chat.py" set "updater=%~dp0update_chat.py"
echo.
echo   大肥鱼  2.0.1 → 2.1.0  离线升级
echo   请先退出旧版聊天程序和托盘窗口。预览后可取消。
echo.
set "package=%~1"
if not defined package set /p "package=将旧版完整包文件夹拖到这里，按回车继续："
if not defined package exit /b 0
set "package=%package:"=%"
if not exist "%package%\runtime\python\python.exe" goto missing
if not exist "%package%\VERSION" goto missing
if /i "%~2"=="check" goto check
"%package%\runtime\python\python.exe" -I -X utf8 -B "%updater%" "%package%\." --interactive
set "rc=%errorlevel%"
pause
exit /b %rc%
:check
"%package%\runtime\python\python.exe" -I -X utf8 -B "%updater%" "%package%\."
exit /b %errorlevel%
:missing
echo 请选择旧版根目录，里面应包含 VERSION、runtime 和 scripts。
pause
exit /b 1
