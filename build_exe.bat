@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Run install.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install -q pyinstaller
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name PersianDubber ^
 --collect-all proctap --collect-all soxr --collect-all pyaudiowpatch --collect-all pycaw --collect-all comtypes --collect-all imageio_ffmpeg --hidden-import pystray._win32 --hidden-import PIL.ImageTk ^
 --collect-submodules google.genai --collect-data certifi --add-data "%~dp0fonts;fonts" --exclude-module scipy --exclude-module pytest ^
 --collect-binaries onnxruntime --collect-submodules yt_dlp --add-data "%~dp0models;models" ^
 --hidden-import filedub --hidden-import textai --hidden-import ytdl --hidden-import vad --hidden-import mini --hidden-import pronounce ^
 --distpath dist --workpath build --specpath build gui.py
echo.
echo Done: dist\PersianDubber.exe
pause
