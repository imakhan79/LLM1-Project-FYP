# Roadmap and progress

Status: [x] done and tested, [~] in progress, [ ] not started

- [x] **Phase 1: Environment setup**
- [~] **Phase 2: Supabase database**
  - [x] Schema applied: 15 tables, constraints, indexes, Row Level Security
  - [x] Live check: callers who are not signed in cannot read any table
  - [x] Code for registration, login, logout, reset and meeting records
  - [ ] Live check: one user cannot access another user's records
        (`database/tests/rls_test.sql`)
  - [ ] Live check: register, log in and save a meeting with a real account
- [~] **Milestone: core prototype (command line)**
  - [x] Audio file to timestamped transcript (tested with synthetic English speech)
  - [x] Keyword matching, offline demo, evidence validation
  - [ ] Real Urdu-English recording
  - [ ] Live Claude request (needs an API key)
  - [ ] Save to Supabase with a real account
- [~] **Phase 3: Audio recording and import**
  - [x] Recorder, pause, resume, level, waveform buffer, no overwriting, playback code
  - [x] FFmpeg conversion to 16 kHz mono WAV
  - [ ] Test with the real microphone and speakers
  - [ ] Live waveform and controls on screen (Phase 9)
- [x] **Phase 4: Digital signal processing**
- [~] **Phase 5: Speech recognition**
  - [x] Language choice, voice detection, progress, background work, corrections
  - [ ] Optional word-level timestamps
  - [ ] Accuracy on real Urdu-English speech and real 10-30 minute meetings
- [~] **Phase 6: Keyword dictionary**
  - [x] Exact, fuzzy, multi-word, Urdu script, context, editor, import and export
  - [ ] Supabase synchronization tested with a real account
- [~] **Phase 7: LLM summarization**
  - [x] Claude, Ollama and demo providers, consent, overlapping chunks
  - [ ] Live Claude and Ollama requests
- [x] **Phase 8: Evidence verification** (simple language rules plus human review)
- [~] **Phase 9: Desktop GUI**
  - [x] 12 screens, light and dark themes, background jobs, automated tests
  - [ ] Real microphone, speakers, account and Claude summary used from the GUI
- [~] **Phase 10: PDF and sharing**
  - [x] PDF, preview, approval, email draft, WhatsApp link, local sharing log
  - [ ] Draft opened in a real email program, real WhatsApp chat
  - [x] Latest approval and its sharing logs saved with the meeting to Supabase
        (tested against the schema file, not yet with a real account)
- [~] **Phase 11: Research and evaluation**
  - [x] Methods A-D, metrics, blind review sheets, CSV, graphs, held-out split
  - [x] Whisper experiment run on synthetic speech (code check only, not a result)
  - [ ] Live Claude or Ollama comparison
  - [ ] Real dataset and results
- [~] **Phase 12: Testing and packaging**
  - [x] PyInstaller build file
  - [x] Windows .exe built and run on this PC: window, demo, PDF preview, Whisper,
        system check (0 failed)
  - [x] 10-minute synthetic English audio transcribed
  - [x] App icon and demo files (synthetic English speech)
  - [ ] .exe on a second PC without Python
- [~] **Browser version** (website home page, no installation)
  - [x] Record, upload, 80 Hz filter, graphs, Whisper, keywords, manual minutes, approval,
        PDF, email and WhatsApp drafts, saved meetings (tested in Edge with synthetic English)
  - [x] AI minutes through a server function with an access code (tested with a fake Claude server)
  - [ ] AI minutes with a real key (owner adds it in Vercel, see docs/ONLINE_AI_SETUP.md)
  - [ ] Real Urdu-English speech, phones, other browsers
- [x] **Documentation**, including engineering concepts in Roman Urdu

## Needs the student
- Anthropic API key with credits (until then: offline demo mode)
- Microphone for recording tests
- 20-30 consented meetings with human-verified transcripts for the research phase
