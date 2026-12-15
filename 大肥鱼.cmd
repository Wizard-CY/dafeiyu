@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if not exist "runtime\python\python.exe" goto missing
if not exist "scripts\setup.cmd" goto missing
if /i "%~1"=="check" goto checkonly
:menu
echo.
echo     大肥鱼  2.1.0    QQ 聊天伙伴
echo     ────────────────────────────
echo     [1] 首次配置       填写机器人、主人与模型密钥
echo     [2] 启动大肥鱼     已配置过的用户选这里
echo     [3] 环境检查       检查安装和配置，不登录 QQ
echo     [4] 故障诊断       生成本机诊断报告
echo     [5] 安装与用法     打开使用说明
echo     [Q] 退出菜单       已启动的服务继续运行
echo.
choice /c 12345Q /n /m "请选择 [1-5 / Q] "
if errorlevel 6 goto done
if errorlevel 5 goto guide
if errorlevel 4 goto diagnose
if errorlevel 3 goto check
if errorlevel 2 goto launch
if errorlevel 1 goto setup
goto done
:setup
call "scripts\setup.cmd"
goto menu
:launch
call "scripts\start.cmd"
set "rc=%errorlevel%"
popd
exit /b %rc%
:check
call "scripts\start.cmd" check
goto menu
:diagnose
call "scripts\diagnose.cmd"
goto menu
:guide
notepad.exe "docs\CHAT.md"
goto menu
:checkonly
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "scripts\start.ps1" -CheckOnly
set "rc=%errorlevel%"
popd
exit /b %rc%
:missing
echo 没找到完整运行环境，请先解压 dafeiyu-2.1.0-full.zip，不能直接在压缩包里启动。
pause
popd
exit /b 1
:done
popd
exit /b 0
