@echo off
cd /d "%~dp0"
py -3.11 -m venv .venv || goto fehler
call .venv\Scripts\activate.bat
pip install -r requirements.txt pyinstaller || goto fehler
pip install --no-deps "git+https://github.com/xavriley/ADTOF-pytorch.git" || goto fehler
python build_exe.py || goto fehler
echo Fertig: dist\DrumScore\DrumScore.exe
pause
exit /b
:fehler
echo Es ist ein Fehler aufgetreten, siehe oben.
pause
