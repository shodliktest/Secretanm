@echo off
chcp 65001 >nul
set "PATH=C:\ffmpeg\bin;C:\Users\SHodlik\AppData\Local\Programs\Python\Python311;C:\Users\SHodlik\AppData\Local\Programs\Python\Python311\Scripts;%PATH%"

if "%~1"=="" (
    set /p "AUDIO_PATH=Audio fayl yo'lini kiriting (yoki faylni shu oynaga tashlab Enter bosing): "
) else (
    set "AUDIO_PATH=%~1"
)

set "AUDIO_PATH=%AUDIO_PATH:"=%"
python "%~dp0auto_doska.py" "%AUDIO_PATH%"
echo.
pause
