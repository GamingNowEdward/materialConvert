@echo off
setlocal DisableDelayedExpansion
set "MC_ENTRY=%~dp0main.py"
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $path=ConvertTo-Json -Compress -InputObject $env:MC_ENTRY; $cmd='import runpy; runpy.run_path(' + $path + ', run_name=''__main__'')'; Set-Clipboard -Value $cmd; Write-Output $cmd"
if errorlevel 1 (
    echo Failed to copy the launch command.
    pause
    exit /b 1
)
echo Launch command copied to clipboard!
pause
