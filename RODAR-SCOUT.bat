@echo off
REM Facebook Community Scout — duplo clique: sync + instala + abre o app.
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\sincronizar-com-github.ps1"
if errorlevel 1 (
    echo.
    echo Falhou. Veja a mensagem acima.
    pause
    exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\abrir-scout.ps1" -Browser -Port 8767
exit /b 0