# Testing

Run `python -m pytest`. Tests use fake AI providers and synthetic audio, so they show that
the code works, not how accurate the system is.

## Packaged app, tested 1 January 2027

Tested on one Windows 10 PC, from a folder outside the project, without Python on PATH.
Speech was computer-generated English, so this does not show accuracy on real meetings.

| Check | Result |
|---|---|
| Window opens and closes | Passed |
| Demo meeting and PDF preview | Passed |
| `MeetMindAI.exe check` | 0 failed, 3 warnings (microphone default, no Claude key, no Ollama) |
| Whisper `small`, 7-second file | Both sentences correct |
| Whisper `small`, 10-minute file (an earlier build) | 72 of 73 repeats found, times in order |

The speed of the 10-minute test is unknown, because the PC went to sleep during it.

## Manual checks still needed

- [ ] Real microphone recording and playback
- [ ] Real Urdu-English speech
- [ ] A real 10-30 minute meeting
- [ ] The .exe on a second PC without Python
- [ ] Claude or Ollama summary
- [ ] Register, sign in, save and sync with Supabase
- [ ] `database/tests/rls_test.sql` prints `RLS TEST PASSED`
- [ ] Email draft opens in the email program; WhatsApp link opens
