@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv || goto loi
if not exist ".venv\da_cai.txt" (
  echo Dang cai thu vien, chi can lam lan dau...
  ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto loi
  echo ok> ".venv\da_cai.txt"
)
if not exist "node_modules\@openai\codex\bin\codex.js" (
  echo Dang cai Codex, can co Node.js...
  call npm install --no-fund --no-audit || goto loi
)
if not exist "home" mkdir home
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto loi
exit /b
:loi
echo.
echo Co loi. Chup lai cua so nay de kiem tra.
pause
