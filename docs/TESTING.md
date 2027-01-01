# Testing

Run `python -m pytest`. Tests use fake AI providers and synthetic audio, so they show that
the code works, not how accurate the system is.

## Manual checks still needed

- [ ] Real microphone recording and playback
- [ ] Real Urdu-English speech
- [ ] A 10-30 minute meeting
- [ ] Claude or Ollama summary
- [ ] Register, sign in, save and sync with Supabase
- [ ] `database/tests/rls_test.sql` prints `RLS TEST PASSED`
- [ ] Email draft opens in the email program; WhatsApp link opens
