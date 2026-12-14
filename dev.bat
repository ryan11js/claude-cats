@echo off
rem Claude Cats dev launcher.
rem
rem   dev                 start the inventory, tier list maker and lineup builder,
rem                       each in its own window, each opening its page
rem   dev inv             inventory editor          http://127.0.0.1:8731/
rem   dev tier            tier list maker           http://127.0.0.1:8732/
rem   dev lineup          lineup builder + planner  http://127.0.0.1:8733/
rem                       (combo tier list at       http://127.0.0.1:8733/combos)
rem   dev update          refresh every source and rebuild db\bc.sqlite
rem   dev rebuild         rebuild from what is already downloaded (no fetch)
rem   dev plan "<stage>" [--crown N] [--ubers N]   plan a stage in this window
rem   dev combos [4crown|none]                     combo tiers in this window
rem   dev check [set]     evaluate a lineup set (default 4_crown_sol)
rem   dev q "SELECT ..."  query the database
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
set "PYTHONIOENCODING=utf-8"
cd /d "%ROOT%"

if not exist "%PY%" (
  echo No virtual environment at .venv. Create it with:
  echo   python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  exit /b 1
)

set "CMD=%~1"
if "%CMD%"=="" goto all
if /i "%CMD%"=="all" goto all
if /i "%CMD%"=="inv" goto inv
if /i "%CMD%"=="tier" goto tier
if /i "%CMD%"=="lineup" goto lineup
if /i "%CMD%"=="update" goto update
if /i "%CMD%"=="rebuild" goto rebuild
if /i "%CMD%"=="plan" goto plan
if /i "%CMD%"=="combos" goto combos
if /i "%CMD%"=="check" goto check
if /i "%CMD%"=="q" goto query
if /i "%CMD%"=="help" goto help
if /i "%CMD%"=="-h" goto help
if /i "%CMD%"=="/?" goto help
echo Unknown command: %CMD%
goto help

:all
call :spawn "Claude Cats - inventory :8731" tools\inventory\serve.py
call :spawn "Claude Cats - tier lists :8732" tools\tierlist\serve.py
call :spawn "Claude Cats - lineups :8733" tools\lineup\serve.py
echo Started the inventory (8731), tier list maker (8732) and lineup builder (8733).
echo Close a window, or press Ctrl+C in it, to stop that server. Work autosaves.
exit /b 0

:inv
"%PY%" tools\inventory\serve.py %2 %3 %4
exit /b %errorlevel%

:tier
"%PY%" tools\tierlist\serve.py %2 %3 %4
exit /b %errorlevel%

:lineup
"%PY%" tools\lineup\serve.py %2 %3 %4
exit /b %errorlevel%

:update
"%PY%" scripts\update.py %2 %3 %4
exit /b %errorlevel%

:rebuild
"%PY%" scripts\update.py --no-fetch %2 %3 %4
exit /b %errorlevel%

:plan
if "%~2"=="" (echo Usage: dev plan "stage name or id" [--crown N] [--ubers N] [--save SET] & exit /b 1)
"%PY%" tools\lineup\plan.py %2 %3 %4 %5 %6 %7 %8 %9
exit /b %errorlevel%

:combos
"%PY%" tools\lineup\combos.py %2 %3
exit /b %errorlevel%

:check
if "%~2"=="" ("%PY%" tools\lineup\check.py 4_crown_sol) else ("%PY%" tools\lineup\check.py %2 %3 %4 %5)
exit /b %errorlevel%

:query
"%PY%" scripts\query.py %2 %3
exit /b %errorlevel%

:help
setlocal enabledelayedexpansion
for /f "delims=" %%L in ('findstr /b /c:"rem " "%~f0"') do (
  set "line=%%L"
  echo(!line:~4!
)
exit /b 0

:: Opens a titled console that keeps running the server; /k keeps it open on a crash
:: so the traceback stays readable.
:spawn
start "%~1" cmd /k ""%PY%" %~2"
exit /b 0
