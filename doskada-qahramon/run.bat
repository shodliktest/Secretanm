@echo off
chcp 65001 >nul
echo === Doskada Qahramon Split-Screen (Offline) ===
if "%~1"=="" (
    set /p VIDEO="Video fayl nomi (masalan video.mp4): "
) else (
    set VIDEO=%~1
)
if "%~2"=="" (
    set /p SUBS="Subtitr JSON fayli (masalan subs.json): "
) else (
    set SUBS=%~2
)
set OUT=%~n1_doskada.mp4
if "%~1"=="" set OUT=tayyor_doskada.mp4

python "%~dp0scripts\split_doskada.py" ^
  --video "%VIDEO%" ^
  --subs "%SUBS%" ^
  --out "%OUT%" ^
  --size 720x1280 --fps 30 --video-margin 36 --intro 2.2 --outro 4.5 --font-style sans --avatar --crf 25

echo.
echo Tayyor fayl: %OUT%
pause
