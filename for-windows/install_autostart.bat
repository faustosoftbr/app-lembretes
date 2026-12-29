@echo off
setlocal
set "WIN_DIR=%~dp0"
if "%WIN_DIR:~-1%"=="\" set "WIN_DIR=%WIN_DIR:~0,-1%"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"

if exist "%WIN_DIR%\AppLembretes.exe" if exist "%WIN_DIR%\AppLembretes-Scheduler.exe" (
  powershell -NoProfile -Command ^
    "$ws = New-Object -ComObject WScript.Shell; ^
     $s1 = $ws.CreateShortcut('%STARTUP%\AppLembretes-Scheduler.lnk'); ^
     $s1.TargetPath = '%WIN_DIR%\AppLembretes-Scheduler.exe'; ^
     $s1.WorkingDirectory = '%WIN_DIR%'; ^
     $s1.Save(); ^
     $s2 = $ws.CreateShortcut('%STARTUP%\AppLembretes-Boot.lnk'); ^
     $s2.TargetPath = '%WIN_DIR%\AppLembretes.exe'; ^
     $s2.Arguments = '--on-boot'; ^
     $s2.WorkingDirectory = '%WIN_DIR%'; ^
     $s2.Save()"
  echo Atalhos criados em: "%STARTUP%"
  echo Iniciando o agendador em segundo plano...
  start "" "%WIN_DIR%\AppLembretes-Scheduler.exe"
  echo Pronto!
  pause
  exit /b 0
)

for /f "delims=" %%I in ('where pythonw 2^>nul') do set "PYW=%%I" & goto :found_pyw
for /f "delims=" %%I in ('where python 2^>nul') do set "PYW=%%I" & goto :found_pyw
echo Python nao encontrado no PATH e arquivos .exe nao encontrados nesta pasta.
pause
exit /b 1

:found_pyw
powershell -NoProfile -Command ^
  "$ws = New-Object -ComObject WScript.Shell; ^
   $s1 = $ws.CreateShortcut('%STARTUP%\AppLembretes-Scheduler.lnk'); ^
   $s1.TargetPath = '%PYW%'; ^
   $s1.Arguments = '\"%WIN_DIR%\scheduler.py\"'; ^
   $s1.WorkingDirectory = '%WIN_DIR%'; ^
   $s1.Save(); ^
   $s2 = $ws.CreateShortcut('%STARTUP%\AppLembretes-Boot.lnk'); ^
   $s2.TargetPath = '%PYW%'; ^
   $s2.Arguments = '\"%WIN_DIR%\lembretes.py\" --on-boot'; ^
   $s2.WorkingDirectory = '%WIN_DIR%'; ^
   $s2.Save()"

echo Atalhos criados em: "%STARTUP%"
echo Iniciando o agendador em segundo plano...
start "" "%PYW%" "%WIN_DIR%\scheduler.py"
echo Pronto!
pause
