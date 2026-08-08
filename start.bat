@echo off
setlocal EnableExtensions

cd /d "%~dp0"
title Novel GUI

set "GUI_HOST=127.0.0.1"
if not defined GUI_PORT set "GUI_PORT=8765"
set "GUI_URL=http://%GUI_HOST%:%GUI_PORT%"
set "DEVELOPER_ARG=--developer-mode"
if /I "%~1"=="--no-developer" set "DEVELOPER_ARG="

if not exist "novel-rag\registry\layout.yaml" (
  echo [ERROR] Novel library was not found under "%CD%\novel-rag".
  goto :failed
)

where npm.cmd >nul 2>nul
if errorlevel 1 (
  echo [ERROR] npm.cmd was not found. Install Node.js or add it to PATH.
  goto :failed
)

where python.exe >nul 2>nul
if not errorlevel 1 (
  set "PYTHON_CMD=python"
) else (
  where py.exe >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python 3 was not found. Install Python or add it to PATH.
    goto :failed
  )
  set "PYTHON_CMD=py -3"
)

rem Load DeepSeek Proposal credentials from api.txt when present.
rem Format:  api:<key> / model:<model> / base url:<https url>
if exist "api.txt" (
  for /f "usebackq tokens=1,* delims=:" %%L in ("api.txt") do (
    if /I "%%L"=="api" set "DEEPSEEK_API_KEY=%%M"
    if /I "%%L"=="model" set "DEEPSEEK_MODEL=%%M"
    if /I "%%L"=="base url" set "DEEPSEEK_BASE_URL=%%M"
  )
)

if not exist "gui\node_modules" (
  echo [Novel GUI] Installing locked frontend dependencies...
  pushd "gui"
  call npm.cmd ci
  if errorlevel 1 (
    popd
    echo [ERROR] Frontend dependency installation failed.
    goto :failed
  )
  popd
)

echo [Novel GUI] Building the frontend...
pushd "gui"
call npm.cmd run build
if errorlevel 1 (
  popd
  echo [ERROR] Frontend build failed.
  goto :failed
)
popd

echo [Novel GUI] Starting %GUI_URL%
echo [Novel GUI] Press Ctrl+C in this window to stop the application.
if defined DEVELOPER_ARG (
  echo [Novel GUI] Backend and server-authorized Developer Mode are enabled.
) else (
  echo [Novel GUI] Backend is enabled; Developer Mode is disabled by request.
)

if not "%NOVEL_GUI_NO_BROWSER%"=="1" (
  start "" powershell.exe -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Milliseconds 1200; Start-Process '%GUI_URL%'"
)

%PYTHON_CMD% -c "from novel_rag.gui_api.server import main; raise SystemExit(main())" ^
  --host "%GUI_HOST%" ^
  --port "%GUI_PORT%" ^
  --library-root "novel-rag" ^
  --index-root "novel-rag\index" ^
  --workspace-root "%CD%" ^
  --static-root "gui\dist" ^
  %DEVELOPER_ARG%

set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo [ERROR] Novel GUI stopped with exit code %EXIT_CODE%.
  goto :failed
)
goto :eof

:failed
echo.
pause
exit /b 1
