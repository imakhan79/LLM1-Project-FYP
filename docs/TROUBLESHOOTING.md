# Troubleshooting

Start with `python -m scripts.diagnose`.

| Problem | Solution |
|---|---|
| `No module named ...` | `source .venv/Scripts/activate`, then `pip install -r requirements.txt` |
| FFmpeg not found | Open a new terminal. If needed: `winget install Gyan.FFmpeg` |
| No microphone | Windows Settings > Privacy > Microphone: allow desktop apps |
| Recording is silent | On the Record screen choose "Microphone Array", not "Stereo Mix". Check the mute key |
| The .exe does not open | Keep `_internal` beside `MeetMindAI.exe`. Read `private/app.log` |
| Transcription is slow | Use the `base` model. This is normal without an NVIDIA GPU |
| Claude not configured | Put `ANTHROPIC_API_KEY` in `.env.local`, then restart |
| Cannot sign in | Confirm the email first and check the internet connection |
| `pip` cannot download | Check the internet connection, then run the command again |
