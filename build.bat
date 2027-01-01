@echo off
rem Builds dist\ThumbnailTester.exe and dist\ThumbnailTesterSetup.exe on this computer.
cd /d "%~dp0"
tasklist /fi "imagename eq ThumbnailTester.exe" 2>nul | find /i "ThumbnailTester.exe" >nul
if not errorlevel 1 (
  echo Thumbnail Tester is still open, so Windows can't replace it.
  echo Close its black window, then run build.bat again.
  pause
  exit /b 1
)
py -3 -m venv .venv || goto fail
.venv\Scripts\python -m pip install --quiet pyinstaller || goto fail
.venv\Scripts\pyinstaller --noconfirm --onefile --name ThumbnailTester --add-data "thumbnail_tester/web;thumbnail_tester/web" thumbnail_tester/__main__.py || goto fail

call :find_inno
if not defined ISCC (
  echo Installing Inno Setup, the free tool that makes the installer...
  winget install --id JRSoftware.InnoSetup -e
  call :find_inno
)
if not defined ISCC (
  echo Inno Setup was not found. Get it from https://jrsoftware.org/isdl.php and run this again.
  goto fail
)
"%ISCC%" /Q installer\setup.iss || goto fail
echo.
echo Done: dist\ThumbnailTesterSetup.exe
pause
exit /b 0

:find_inno
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if exist "%LocalAppData%\Programs\Inno Setup 7\ISCC.exe" set "ISCC=%LocalAppData%\Programs\Inno Setup 7\ISCC.exe"
exit /b 0

:fail
echo Build failed. See the message above.
pause
exit /b 1
