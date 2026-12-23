import os, shutil, sys, sysconfig
import PyInstaller.__main__

args = ["app.py", "--name", "DrumScore", "--onedir", "--windowed", "--icon", "icon.ico", "--noconfirm", "--add-data", f"index.html{os.pathsep}."]
for tool in ("ffmpeg", "ffprobe", "deno"):
    path = shutil.which(tool) or shutil.which(tool, path=sysconfig.get_path("scripts"))
    if not path:
        sys.exit(f"{tool} nicht gefunden. Siehe ANLEITUNG.md, Schritt 1.")
    args += ["--add-binary", f"{os.path.realpath(path)}{os.pathsep}."]
for pkg in ("demucs", "adtof_pytorch", "librosa", "pretty_midi", "yt_dlp", "yt_dlp_ejs", "webview"):
    args += ["--collect-all", pkg]
PyInstaller.__main__.run(args)
