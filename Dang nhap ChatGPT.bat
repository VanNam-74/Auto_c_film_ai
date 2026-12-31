@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "home" mkdir home
set "CODEX_HOME=%~dp0home"
set "OPENAI_API_KEY="
set "CODEX_API_KEY="
node "node_modules\@openai\codex\bin\codex.js" login
echo.
node "node_modules\@openai\codex\bin\codex.js" login status
pause
