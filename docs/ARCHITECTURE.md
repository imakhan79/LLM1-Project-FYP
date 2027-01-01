# System architecture

This is the planned design. See `TASKS.md` for which parts are implemented.

```mermaid
flowchart LR
    MIC[Microphone] --> REC[audio: record / convert]
    FILE[Audio or video file] --> REC
    REC -->|original kept| RAW[(private/ WAV)]
    REC --> DSP[audio: DSP filters]
    DSP --> ASR[speech: Faster-Whisper]
    ASR -->|timestamped segments| DICT[dictionary: keyword matching + context]
    DICT --> LLM[ai: Claude / Ollama / demo]
    ASR --> LLM
    LLM -->|structured JSON| VER[ai: evidence verifier]
    ASR --> VER
    VER --> HUMAN[Human review]
    HUMAN --> PDF[export: PDF and sharing]
    HUMAN --> DB[(Supabase)]
```

## Responsibilities

| Package | Responsibility |
|---|---|
| `config` | Settings and secrets loading |
| `audio` | Recording, conversion, DSP |
| `speech` | Speech to timestamped segments |
| `dictionary` | Normalization, keyword matching, context |
| `ai` | Providers, prompts, schemas, verification |
| `database` | Authentication and Row Level Security protected storage |
| `services` | Meeting workflow shared by the screens, approval rules |
| `gui` | PySide6 screens, no business logic |
| `export` | PDF, email preparation, WhatsApp sharing |
| `research` | Metrics, experiments, graphs |

## Key decisions

- Meetings are stored first in `private/meetings`, one folder each. Saving to
  Supabase is a separate, confirmed action, and audio is never uploaded.
- Long work runs on one background thread. Service methods return updated copies,
  and only the GUI thread saves them.
- An approval stores hashes of the document and recipients. If either changes, the
  hashes no longer match and the approval stops being valid.

- The original recording is never modified, and processing preserves timing, so
  an evidence timestamp always points to the right moment.
- Each transcript segment has an ID. The AI must cite these IDs, and the verifier
  checks them.
- The app works without cloud services in demo mode, using labeled sample data.
- Access control is enforced by the database, not only by the application.
