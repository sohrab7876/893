@echo off
setlocal
cd /d "%~dp0"

echo ========================================
echo  Batch Video Studio - Build Script
echo ========================================

py -3.11 --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python 3.11 not found. Install it first.
    pause
    exit /b 1
)

echo [1/4] Cleaning previous builds...
if exist dist rmdir /s /q dist
if exist build rmdir /s /q build
if exist *.spec del /q *.spec

echo [2/4] Creating virtual environment...
py -3.11 -m venv .venv
call .venv\Scripts\activate.bat

echo [3/4] Installing dependencies...
python -m pip install --upgrade pip wheel setuptools
pip install -r requirements.txt pyinstaller

echo [4/4] Building executable...
pyinstaller --noconfirm --clean --windowed ^
    --name BatchVideoStudio ^
    --onedir ^
    --exclude-module tkinter ^
    --exclude-module matplotlib ^
    --exclude-module unittest ^
    --exclude-module curses ^
    --exclude-module sqlite3 ^
    --exclude-module PyQt5 ^
    --exclude-module PyQt6 ^
    --exclude-module PySide6.QtQml ^
    --exclude-module PySide6.QtQuick ^
    --exclude-module PySide6.QtWebEngine ^
    --exclude-module PySide6.QtWebEngineCore ^
    --exclude-module PySide6.QtMultimedia ^
    --exclude-module PySide6.QtMultimediaWidgets ^
    --exclude-module PySide6.QtOpenGL ^
    --exclude-module PySide6.QtPrintSupport ^
    --exclude-module PySide6.QtStateMachine ^
    --exclude-module PySide6.QtTest ^
    --exclude-module PySide6.QtXml ^
    --exclude-module cv2.dnn ^
    --exclude-module cv2.gapi ^
    --exclude-module cv2.ml ^
    --exclude-module cv2.wechat_qrcode ^
    --exclude-module cv2.fisheye ^
    --exclude-module cv2.ovis ^
    --exclude-module cv2.bgsegm ^
    --hidden-import PySide6 ^
    --hidden-import PySide6.QtCore ^
    --hidden-import PySide6.QtGui ^
    --hidden-import PySide6.QtWidgets ^
    --hidden-import PySide6.QtSvg ^
    --hidden-import PySide6.QtNetwork ^
    --hidden-import cv2 ^
    --hidden-import cv2.cuda ^
    --hidden-import numpy ^
    --hidden-import numpy.core._dtype_ctypes ^
    --hidden-import secrets ^
    --collect-all imageio_ffmpeg ^
    main.py

if errorlevel 1 goto failed

echo.
echo Copying FFmpeg binary...
if not exist "dist\BatchVideoStudio\ffmpeg" mkdir "dist\BatchVideoStudio\ffmpeg"
for /f "delims=" %%i in ('python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"') do (
    copy "%%i" "dist\BatchVideoStudio\ffmpeg\ffmpeg.exe" >nul
)

echo.
echo ========================================
echo  Build complete!
echo  Output: dist\BatchVideoStudio\
echo ========================================
echo.
pause
exit /b 0

:failed
echo.
echo Build failed. Review the error above.
pause
exit /b 1
