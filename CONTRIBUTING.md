# Contributing to Pronto

Bug reports, fixes and ideas are welcome. For anything large, open an issue first so that we can agree on the direction.

## Set up

You need Windows 10 or 11 and Python 3.11.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -r requirements/core.txt pytest pywin32 comtypes
.venv\Scripts\pip install fastapi "uvicorn[standard]" python-multipart playwright
.venv\Scripts\python scripts\run_tests_parallel.py
```

This is what the build machine uses to run the tests. It is also enough for chat and files. For voice and the rest, see the module list in [`features.py`](openpronto/system/features.py), or install everything with `requirements/full.txt` (NVIDIA graphics card, several GB).

To talk to a real model, install [Ollama](https://ollama.com) and run `python main.py`. If you also use Pronto yourself, set `PRONTO_DATA_DIR` to an empty folder first, so that your own chats stay separate.

## Where things are

| Folder | What is in it |
| --- | --- |
| `openpronto/` | `config.py` (settings and folders) and `core.py` (shared state), which every part uses |
| `openpronto/ui/` | The windows: the app window, the small panel, colours, characters and keyboard shortcuts. |
| `openpronto/chat/` | One conversation: the turn loop, quick commands, jobs with several steps and what is kept of a chat. |
| `openpronto/models/` | The connection to Ollama and the optional cloud model, choosing a model for this PC and keeping it running. |
| `openpronto/tools/` | What the model can call: files, commands, the web, MCP servers and skills. |
| `openpronto/agents/` | Web and desktop agents, screen understanding, routines and Teach mode. |
| `openpronto/coder/` | The Coder, the sandbox it runs code in, Git information and the website builder. |
| `openpronto/memory/` | Facts, the library of your folders, lessons from earlier jobs, export and import. |
| `openpronto/safety/` | Approvals, the folders Pronto may use, undo, offline mode, setup modes, saved logins and the local trace log. |
| `openpronto/voice/` | Microphones, speech recognition, speech and sounds. |
| `openpronto/study/` | Exam preparation: notes, quizzes and the Study page. |
| `openpronto/phone/` | The phone page, Telegram, waking this PC and the API for other programs. |
| `openpronto/media/` | Video, music and animated films. Most of it needs extra programs. |
| `openpronto/system/` | This PC: modules, memory and battery, lights, differences between systems, and function checks. |
| `openpronto/orchestrator/` | An experimental library. The app uses one part of it, behind a switch marked experimental. |
| `main.py` | Starts Pronto. Shortcuts and the launcher point to it, so it stays in the top folder. |
| `assets/`, `skills/` | Icons, the phone page, the demo voice and the built-in skills |
| `tests/`, `scripts/`, `benchmarks/` | Tests, helper scripts and measurements |
| `installer/`, `requirements/` | The Windows installer and the lists of packages |
| `docs/`, `site/` | Guides and the website |

Use full imports, such as `from openpronto.models import hw_setup`. A new file goes into the folder that fits its job.
The version number is in `openpronto/__init__.py` and in `installer/OpenProntoSetup.iss`. A test checks that they agree.

[TECHNICAL.md](docs/TECHNICAL.md) explains the architecture and which file does what. [scripts/README.md](scripts/README.md) lists the scripts.

No programming needed: [write a skill](docs/MAKE_A_SKILL.md) and share it in the library.

Not sure where to start? Look for issues labelled **good first issue**, or run `python benchmarks/everyday.py` and pick a prompt that your model gets wrong.

## Before you open a pull request

- Run the tests. `python scripts/run_tests_parallel.py` runs the files at the same time.
- Add a test that fails without your change.
- A tool that changes something must ask first: route it through `safety_gate.gate` or `pc_tools.run`.
- A new connection to the internet must respect offline mode. Check with `python scripts/verify_offline.py`, and add it to the table in the [privacy policy](docs/PRIVACY_POLICY.md).
- If you claim that something got better, say how you measured it, on which model and PC.
- A new dependency goes into [THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) with its licence.
- Comments say why, in plain words. Match the style of the file you edit.

By contributing you agree that your work is released under the [MIT License](LICENSE).
