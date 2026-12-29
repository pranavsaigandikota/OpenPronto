# Contributing to Pronto

Bug reports, fixes and ideas are welcome. For anything large, open an issue first so that we can agree on the direction.

## Set up

You need Windows 10 or 11 and Python 3.11.

```powershell
py -3.11 -m venv .venv
.venv\Scripts\pip install -r requirements-core.txt pytest pywin32 comtypes
.venv\Scripts\pip install fastapi "uvicorn[standard]" python-multipart playwright
.venv\Scripts\python scripts\run_tests_parallel.py
```

This is what the build machine uses to run the tests. It is also enough for chat and files. For voice and the rest, see the module list in [`features.py`](features.py), or install everything with `requirements.txt` (NVIDIA graphics card, several GB).

To talk to a real model, install [Ollama](https://ollama.com) and run `python main.py`. If you also use Pronto yourself, set `PRONTO_DATA_DIR` to an empty folder first, so that your own chats stay separate.

## Where things are

[TECHNICAL.md](TECHNICAL.md) explains the architecture and which file does what. [scripts/README.md](scripts/README.md) lists the scripts.

No programming needed: [write a skill](docs/MAKE_A_SKILL.md) and share it in the library.

Not sure where to start? Look for issues labelled **good first issue**, or run `python benchmarks/everyday.py` and pick a prompt that your model gets wrong.

## Before you open a pull request

- Run the tests. `python scripts/run_tests_parallel.py` runs the files at the same time.
- Add a test that fails without your change.
- A tool that changes something must ask first: route it through `safety_gate.gate` or `pc_tools.run`.
- A new connection to the internet must respect offline mode. Check with `python scripts/verify_offline.py`, and add it to the table in the [privacy policy](docs/PRIVACY_POLICY.md).
- If you claim that something got better, say how you measured it, on which model and PC.
- A new dependency goes into [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) with its licence.
- Comments say why, in plain words. Match the style of the file you edit.

By contributing you agree that your work is released under the [MIT License](LICENSE).
