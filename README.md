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
- [Engineering concepts (Roman Urdu)](docs/ENGINEERING_CONCEPTS.md)
- [Research methodology](docs/RESEARCH_METHODOLOGY.md)
- [Testing](docs/TESTING.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Demo files](website/demo): fictional meeting read by computer voices, script and sample PDF
- [Use online, no installation](https://llm1-project-fyp.vercel.app): transcript, keywords and minutes in the browser. AI minutes need [a one-time setup](docs/ONLINE_AI_SETUP.md)
- [About the project](https://llm1-project-fyp.vercel.app/about.html)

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
