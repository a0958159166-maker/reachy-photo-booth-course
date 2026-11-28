@echo off
REM Reachy Photo Booth - laptop launcher (remote mode only)
REM Put this file in the same folder as laptop_cam.py

REM ===== Change these two lines for your DGX =====
set DGX_HOST=192.168.50.13
set DGX_USER=nkust
REM ===============================================

cd /d "%~dp0"

if not exist "laptop_cam.py" (
  echo [ERROR] laptop_cam.py not found in %~dp0
  pause
  exit /b 1
)

start "CAMERA - keep open" cmd /k python laptop_cam.py
timeout /t 3 >nul
REM ExitOnForwardFailure: if a port is busy, stop right away and say so (instead of a half-working tunnel)
REM ServerAlive: detect a dead connection within ~45 seconds
start "DGX TUNNEL - keep open" cmd /k "ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -R 14747:127.0.0.1:4747 -L 9000:127.0.0.1:9000 -L 9010:127.0.0.1:9010 %DGX_USER%@%DGX_HOST% & echo. & echo [TUNNEL CLOSED] If you saw 'forwarding failed': & echo   port 14747 - on DGX run: sudo fuser -k 14747/tcp & echo   port 9000/9010 - stop VS Code port forwarding for 9000/9010 & echo Then close both windows and run start_booth.bat again."

echo.
echo Two windows opened:
echo   1. CAMERA      - should say the stream has started
echo   2. DGX TUNNEL  - type your DGX password there, then it stays still
echo      (no message = OK. Any "forwarding failed" = not OK, see the hint in that window)
echo.
echo Then run on DGX:  booth-start
echo.
pause
