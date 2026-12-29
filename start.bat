@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYW="

for /f "delims=" %%I in ('where pyw 2^>nul') do (
    if not defined PYW set "PYW=%%I"
)
if not defined PYW (
    for /f "delims=" %%I in ('where pythonw 2^>nul') do (
        echo %%I | find /I "WindowsApps" >nul
        if errorlevel 1 if not defined PYW set "PYW=%%I"
    )
)

if defined PYW (
    start "" "%PYW%" "%~dp0SteamAutoTranslator.pyw"
) else (
    python "%~dp0SteamAutoTranslator.pyw"
    if errorlevel 1 pause
)
