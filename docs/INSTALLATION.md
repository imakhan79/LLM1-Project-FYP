# Installation (Windows, Git Bash)

Requires Windows 10 or later and about 5 GB of free disk space.

```bash
winget install -e --id Python.Python.3.11 --scope user
winget install -e --id Gyan.FFmpeg
```

Close and reopen Git Bash, then from the project folder:

```bash
py -3.11 -m venv .venv
source .venv/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
[ -f .env.local ] || cp .env.example .env.local
python -m scripts.diagnose
```

## Windows .exe

```bash
python -m pip install -r requirements-dev.txt
python -m PyInstaller --noconfirm meetmind.spec
```

The result is the folder `dist/MeetMindAI` (about 500 MB). Keep `MeetMindAI.exe` and
`_internal` together.

- **Copy the folder out of `dist` before using it**, for example to `C:\MeetMindAI`. A new
  build deletes everything in `dist/MeetMindAI`, including meetings saved there.
- Do not put it in `Program Files`, because the app saves `private/` beside the `.exe`.
- Put `.env.local` beside the `.exe`. Never give other people a copy with your `.env.local`
  or `private` folder.
- FFmpeg must be installed on the computer.
- The research commands are not in the `.exe`. Run them from the source code.
- The first transcription downloads the Whisper model, which needs internet.
- The file is not digitally signed, so Windows SmartScreen can show a warning.

## Common errors (Roman Urdu)

| Error | Matlab aur hal |
|---|---|
| `No suitable Python runtime found` | Python 3.11 install nahi hai. Upar wali `winget` command chalayein aur terminal dobara kholein. |
| `ffmpeg: command not found` | PATH abhi update nahi hua. Git Bash (ya VS Code) band kar ke dobara kholein. |
| `No module named ...` | Virtual environment active nahi. `source .venv/Scripts/activate` chalayein. |
| `Read timed out` during pip | Internet slow hai. Wohi `pip install` command dobara chalayein. |
| `No space left on device` | Disk bhar gayi hai. Jagah khali kar ke dobara install karein. |
| `DLL load failed` | Microsoft Visual C++ Redistributable (x64) install karein. |
| `unexpected keyword argument 'metadata_errors'` | Faster-Whisper aur PyAV ke versions match nahi karte. App audio khud parhti hai, is liye hamesha `main.py` istemal karein. |
