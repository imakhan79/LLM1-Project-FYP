# User guide

Start the app with `python main.py`.

1. **Record meeting** or **Upload audio/video.** Enter a title. Record only with
   everyone's agreement.
2. **Audio preprocessing.** Optionally click *Process audio* and compare the graphs
   and sound. Choose original or processed audio, then click *Transcribe*. The first
   use of each Whisper model downloads it.
3. **Transcript.** Double-click text to correct it. The original text is kept.
4. **AI summary.** Click *Generate*. The app asks before sending a transcript to a
   cloud service. Click a time to hear the recording. Use *Confirm item* or
   *Reject item* after checking each item, and *Edit* to make a new version.
5. **PDF and sharing.** Enter emails or phone numbers, check the preview and click
   *Approve*. *Prepare email* opens an unsent draft with the PDF attached. *Open
   WhatsApp* opens a chat where you attach the PDF yourself.

**Demo:** *Create demo meeting* on the dashboard shows the workflow with sample data.
It has no audio, uses no AI and is not counted in the totals.

**Keyword dictionary:** edits apply after *Save*, to the next transcript or summary.

**Supabase:** sign in on *Account*, then use *Save to Supabase* in *Meeting history*.
This saves the newest minutes, their latest approval and the messages prepared under it.

## What the automatic check means

"Evidence exists" means that the cited transcript segment exists and simple rules
found no problem. It does not prove that the statement is correct.

## Privacy

Recordings and transcripts are stored unencrypted in `private/`. Anyone who can use
this Windows account can read them, even when you are signed out of the app.
