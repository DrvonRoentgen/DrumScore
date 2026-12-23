# DrumScore Drag & Drop

## Windows: .exe bauen
1. In PowerShell: `winget install Python.Python.3.11 Git.Git Gyan.FFmpeg`, danach neu anmelden.
2. ZIP entpacken (kurzer Pfad, z. B. `C:\DrumScore`) und `EXE_bauen.bat` doppelklicken. Das dauert eine Weile und braucht mehrere GB Platz.
3. Starten: `dist\DrumScore\DrumScore.exe`. Den ganzen Ordner `DrumScore` zusammenlassen. Beim ersten Song wird das Demucs-Modell aus dem Internet geladen.

## Ohne .exe: installieren
1. Python 3.11, Git und FFmpeg installieren.
   - Windows (PowerShell): `winget install Python.Python.3.11 Git.Git Gyan.FFmpeg`
   - Mac: `brew install python@3.11 git ffmpeg`
2. Diesen Ordner entpacken und darin ein Terminal öffnen.
3. Umgebung anlegen und aktivieren:
   - Windows: `py -3.11 -m venv .venv` und dann `.venv\Scripts\activate`
   - Mac/Linux: `python3.11 -m venv .venv` und dann `source .venv/bin/activate`
4. `pip install -r requirements.txt`
5. `pip install --no-deps "git+https://github.com/xavriley/ADTOF-pytorch.git"`

## Starten
Umgebung aktivieren (Schritt 3, zweiter Befehl), dann `python app.py`.
Es öffnet sich ein eigenes Programmfenster.

## Wenn etwas hakt
- YouTube-Download schlägt fehl: `pip install -U "yt-dlp[default]"`
- Meldet PowerShell beim Aktivieren eine gesperrte Skriptausführung:
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## Hinweise
- YouTubes Nutzungsbedingungen erlauben das Herunterladen grundsätzlich nicht. Nutze eigene oder freigegebene Aufnahmen.
- Das Erkennungsmodell ADTOF ist nur für nicht-kommerzielle Nutzung lizenziert (CC BY-NC-SA 4.0).
