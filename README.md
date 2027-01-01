# MeetMind AI

LLM-Based Speech Summarization Using Keyword Dictionary for Urdu-English
Conversations. An Electrical Engineering Final Year Project.

MeetMind AI is being built as a Windows desktop application that turns
Urdu-English meeting recordings into evidence-linked English minutes.
**It is under development:** see [TASKS.md](TASKS.md) for what works today.

- [Installation](docs/INSTALLATION.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Full project brief](docs/BRIEF.md)

- [User guide](docs/USER_GUIDE.md)
- [Database setup](docs/DATABASE_SETUP.md)

## Start the app

```bash
source .venv/Scripts/activate
python main.py
```

## Check your setup

```bash
source .venv/Scripts/activate
python -m scripts.diagnose
python -m pytest
```
