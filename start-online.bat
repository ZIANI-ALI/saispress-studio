@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Installation l merra lowla...
  python -m venv .venv || goto :err
  .venv\Scripts\python -m pip install -q -r requirements.txt || goto :err
)
if not exist .env copy .env.example .env >nul
echo.
echo   SaisPress Studio: kankhrj l app en ligne (Cloudflare Tunnel)...
echo.
.venv\Scripts\python -m studio.online
pause
exit /b
:err
echo Mochkil f l installation. Khass Python 3.12+ o ffmpeg.
pause
