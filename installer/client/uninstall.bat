@echo off
rem Weavewise Client uninstaller - removes shortcuts, registry entry and
rem program files. The saved Host address (%LOCALAPPDATA%\WeavewiseClient)
rem is left in place so a reinstall reconnects automatically; delete that
rem folder manually for a clean removal.
setlocal
set "APPDIR=%~dp0"

taskkill /IM WeavewiseClient.exe /F >nul 2>&1

del "%USERPROFILE%\Desktop\Weavewise Client.lnk" >nul 2>&1
del "%USERPROFILE%\OneDrive\Desktop\Weavewise Client.lnk" >nul 2>&1
rmdir /s /q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Weavewise Client" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\WeavewiseClient" /f >nul 2>&1

for %%F in ("%APPDIR%*.*") do if /I not "%%~nxF"=="uninstall.bat" del /q "%%F"
for /d %%D in ("%APPDIR%*") do rmdir /s /q "%%D"
endlocal
rem Delete this script itself after exit (a running .bat cannot remove itself
rem cleanly - deleting it inline makes cmd print "batch file cannot be found").
start "ww-uninstall-cleanup" /min powershell.exe -NoProfile -Command "Start-Sleep -Seconds 2; Remove-Item -LiteralPath '%~f0' -Force -ErrorAction SilentlyContinue"
