@echo off
rem Claude Cats dev launcher. Run it with no arguments (or double-click it) for the menu.
rem
rem Shortcuts that skip the menu:
rem   dev inv             inventory editor          http://127.0.0.1:8731/
rem   dev tier            tier list maker           http://127.0.0.1:8732/
rem   dev lineup          lineup builder + planner  http://127.0.0.1:8733/
rem   dev all             all three, each in its own window
rem   dev update          refresh every source and rebuild db\bc.sqlite
rem   dev rebuild         rebuild from what is already downloaded (no fetch)
rem   dev plan "<stage>" [--crown N] [--ubers N] [--save SET]
rem   dev combos [4crown|none] [N]
rem   dev check [set]     evaluate a lineup set (default 4_crown_sol)
rem   dev render <list>   render a tier list (or --all)
rem   dev q "SELECT ..."  query the database
setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
set "PYTHONIOENCODING=utf-8"
cd /d "%ROOT%"

if not exist "%PY%" (
  echo No virtual environment at .venv. Create it with:
  echo   python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

set "CMD=%~1"
if "%CMD%"=="" goto menu
if /i "%CMD%"=="menu" goto menu
if /i "%CMD%"=="all" goto all
if /i "%CMD%"=="inv" goto inv
if /i "%CMD%"=="tier" goto tier
if /i "%CMD%"=="lineup" goto lineup
if /i "%CMD%"=="update" goto update
if /i "%CMD%"=="rebuild" goto rebuild
if /i "%CMD%"=="plan" goto plan
if /i "%CMD%"=="combos" goto combos
if /i "%CMD%"=="check" goto check
if /i "%CMD%"=="render" goto render
if /i "%CMD%"=="q" goto query
if /i "%CMD%"=="help" goto help
if /i "%CMD%"=="-h" goto help
if /i "%CMD%"=="/?" goto help
echo Unknown command: %CMD%
goto help

:: ---------------------------------------------------------------- shortcuts

:all
call :open 8731 / tools\inventory\serve.py inventory
call :open 8732 / tools\tierlist\serve.py "tier lists"
call :open 8733 / tools\lineup\serve.py lineups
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

:render
if "%~2"=="" (echo Usage: dev render ^<tier list folder^> ^| --all & exit /b 1)
"%PY%" tools\tierlist\render.py %2 %3 %4 %5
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

:: --------------------------------------------------------------------- menu

:menu
title Claude Cats
cls
call :status 8731 S1
call :status 8732 S2
call :status 8733 S3
echo.
echo   CLAUDE CATS
echo   ===========
echo.
echo   Open in the browser
echo     1  Inventory editor                 :8731  %S1%
echo     2  Tier list maker                  :8732  %S2%
echo     3  Lineup builder and stage planner :8733  %S3%
echo     4  Combo tier list                  :8733/combos
echo     5  All three
echo.
echo   Data
echo     6  Update: fetch every source and rebuild the database
echo     7  Rebuild only, from what is already downloaded
echo.
echo   Lineups
echo     8  Plan a stage
echo     9  Combo tier list, as text
echo    10  Check a lineup set
echo    11  Render a lineup set to PNG
echo.
echo   Tier lists
echo    12  Render a tier list to PNG + descriptions
echo    13  Import one of XSkull's pages
echo.
echo   Other
echo    14  Query the database
echo     Q  Quit
echo.
set "pick="
set /p "pick=  Choose: "
if not defined pick goto menu
if /i "%pick%"=="q" exit /b 0
if "%pick%"=="1" (call :open 8731 / tools\inventory\serve.py inventory & goto menu)
if "%pick%"=="2" (call :open 8732 / tools\tierlist\serve.py "tier lists" & goto menu)
if "%pick%"=="3" (call :open 8733 / tools\lineup\serve.py lineups & goto menu)
if "%pick%"=="4" (call :open 8733 /combos tools\lineup\serve.py lineups & goto menu)
if "%pick%"=="5" (call :all & goto menu)
if "%pick%"=="6" goto m_update
if "%pick%"=="7" goto m_rebuild
if "%pick%"=="8" goto m_plan
if "%pick%"=="9" goto m_combos
if "%pick%"=="10" goto m_check
if "%pick%"=="11" goto m_lrender
if "%pick%"=="12" goto m_render
if "%pick%"=="13" goto m_import
if "%pick%"=="14" goto m_query
goto menu

:m_update
cls
"%PY%" scripts\update.py
goto done

:m_rebuild
cls
"%PY%" scripts\update.py --no-fetch
goto done

:m_plan
cls
echo   Plan a stage. Type a stage name (or part of one) or a stage id.
echo.
set "stage="
set /p "stage=  Stage: "
if not defined stage goto menu
set "crown=4"
set /p "crown=  Crown 1-4 [4]: "
set "ubers=0"
if not "%crown%"=="4" set /p "ubers=  Uber slots 0-10 [0]: "
set "saveto="
set /p "saveto=  Save into lineup set (blank = don't save): "
echo.
if defined saveto (
  "%PY%" tools\lineup\plan.py "%stage%" --crown %crown% --ubers %ubers% --save "%saveto%"
) else (
  "%PY%" tools\lineup\plan.py "%stage%" --crown %crown% --ubers %ubers%
)
goto done

:m_combos
cls
set "restr=4crown"
set /p "restr=  Restriction, 4crown or none [4crown]: "
set "top=30"
set /p "top=  How many [30]: "
echo.
"%PY%" tools\lineup\combos.py %restr% %top%
goto done

:m_check
cls
call :pick lineups "Lineup set"
if not defined PICKED goto menu
echo.
"%PY%" tools\lineup\check.py "%PICKED%"
goto done

:m_lrender
cls
call :pick lineups "Lineup set, or all"
if not defined PICKED goto menu
echo.
if /i "%PICKED%"=="all" ("%PY%" tools\lineup\render.py --all) else ("%PY%" tools\lineup\render.py "%PICKED%")
goto done

:m_render
cls
call :pick tier_lists "Tier list, or all"
if not defined PICKED goto menu
echo.
if /i "%PICKED%"=="all" ("%PY%" tools\tierlist\render.py --all) else ("%PY%" tools\tierlist\render.py "%PICKED%")
goto done

:m_import
cls
echo   The page name is the end of its URL on battlecatstierlist.com, e.g. advent-cats
echo.
set "page="
set /p "page=  Page: "
if not defined page goto menu
echo.
"%PY%" tools\tierlist\import_xskull.py "%page%"
goto done

:m_query
cls
echo   SQL against db\bc.sqlite. Blank line to go back. "schema" lists the tables.
:m_query_loop
echo.
set "sql="
set /p "sql=  sql> "
if not defined sql goto menu
if /i "%sql%"=="schema" ("%PY%" scripts\query.py --schema) else ("%PY%" scripts\query.py "%sql%")
goto m_query_loop

:done
echo.
pause
goto menu

:: ------------------------------------------------------------------ helpers

:: :status PORT VAR  sets VAR to "(running)" when something is listening on PORT.
:status
set "%2="
netstat -ano -p tcp | findstr /r /c:":%1 .*LISTENING" >nul && set "%2=(running)"
exit /b 0

:: :open PORT PATH SCRIPT TITLE  starts the server in its own window unless it is
:: already up, waits for it to listen, then opens PATH in the browser.
:: cmd /k keeps the window open on a crash so the traceback stays readable.
:open
call :status %1 UP
if defined UP goto open_browser
start "Claude Cats - %~4 :%1" cmd /k ""%PY%" %3 --no-open"
set /a tries=0
:open_wait
timeout /t 1 /nobreak >nul
set /a tries+=1
call :status %1 UP
if not defined UP if %tries% lss 20 goto open_wait
if not defined UP (echo   The %~4 server did not start; check its window. & pause & exit /b 1)
:open_browser
start "" "http://127.0.0.1:%1%~2"
exit /b 0

:: :pick DIR PROMPT  numbers the folders in DIR and sets PICKED to the chosen
:: folder name ("all" passes through), or leaves it empty.
:pick
set "PICKED="
setlocal enabledelayedexpansion
set n=0
for /d %%D in ("%~1\*") do (
  set /a n+=1
  set "item!n!=%%~nxD"
  echo    !n!  %%~nxD
)
echo.
set "ans="
set /p "ans=  %~2: "
set "out="
if defined ans (
  if defined item!ans! (set "out=!item%ans%!") else if exist "%~1\!ans!\" (set "out=!ans!") else if /i "!ans!"=="all" (set "out=all")
)
endlocal & set "PICKED=%out%"
exit /b 0
