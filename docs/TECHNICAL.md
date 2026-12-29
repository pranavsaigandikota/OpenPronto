# Technical guide

[Back to the README](../README.md)

How Pronto is built, and where to find things. For measurements, see [benchmarks](../benchmarks/README.md). To change the code, see [CONTRIBUTING.md](../CONTRIBUTING.md).

## Architecture

Pronto is one Python 3.11 process with a PyQt6 window. Models run in [Ollama](https://ollama.com), a separate program on the same PC. State is kept in SQLite and JSON files under `data/`, logs under `logs/`.

```mermaid
flowchart TD
    V[Voice<br>audio_io.py] --> B
    W[Window<br>workspace_ui.py] --> B[Chat and quick commands<br>brain.py, instant.py]
    W --> J[Jobs on files<br>work_loop.py, pc_tools.py]
    W --> C[Coder<br>coder.py]
    P[Phone, Telegram] --> B
    R[Routines<br>routines.py] --> A[Web and desktop agents<br>swarm.py, computer_use.py]
    B --> A
    B & J & C & A --> M[Models<br>ollama_client.py, cloud_brain.py]
    B & J --> K[(Memory, library, skills<br>memory_engine.py, library.py, skills.py)]
    J & C --> G{Approval<br>pc_tools.py, safety_gate.py}
    B --> G
    G --> T[Files, PowerShell, MCP servers]
    J & C --> S[Sandbox<br>sandbox.py]
    N[net_policy.py: offline mode and requests from this PC only] -.- M & T & A
```

## The main parts

All code is in the `openpronto/` package. Paths below start there.

| Folder | What is in it |
| --- | --- |
| `openpronto/` | `config.py` (settings and folders) and `core.py` (shared state), which every part uses |
| `ui/` | The windows: the app window, the small panel, colours, characters and keyboard shortcuts. |
| `chat/` | One conversation: the turn loop, quick commands, jobs with several steps and what is kept of a chat. |
| `models/` | The connection to Ollama and the optional cloud model, choosing a model for this PC and keeping it running. |
| `tools/` | What the model can call: files, commands, the web, MCP servers and skills. |
| `agents/` | Web and desktop agents, screen understanding, routines and Teach mode. |
| `coder/` | The Coder, the sandbox it runs code in, Git information and the website builder. |
| `memory/` | Facts, the library of your folders, lessons from earlier jobs, export and import. |
| `safety/` | Approvals, the folders Pronto may use, undo, offline mode, setup modes, saved logins and the local trace log. |
| `voice/` | Microphones, speech recognition, speech and sounds. |
| `study/` | Exam preparation: notes, quizzes and the Study page. |
| `phone/` | The phone page, Telegram, waking this PC and the API for other programs. |
| `media/` | Video, music and animated films. Most of it needs extra programs. |
| `system/` | This PC: modules, memory and battery, lights, differences between systems, and function checks. |
| `orchestrator/` | An experimental library. The app uses one part of it, behind a switch marked experimental. |

### Chat: `chat/brain.py`

Runs one turn at a time for typed, spoken and phone messages. It gathers the recent chat, matching memories and, when the question needs it, a screenshot, then streams the reply sentence by sentence to the voice. `chat/instant.py` answers exact phrases such as "open my downloads folder" without a model. `chat/chat_context.py` turns the oldest part of a long chat into short notes.

Every request uses the same context size, because a different one makes Ollama load the model again.

### Jobs on files: `chat/work_loop.py`, `tools/pc_tools.py`, `chat/agent_profile.py`

A request with several parts goes through plan, check the plan, do, verify and repair. The model divides the work, and code decides what counts as proof by looking at the disk. Repairs are limited to two. We [measured](../benchmarks/README.md#plan-check-do-verify) why the model's own checks can't be trusted. `tools/pc_tools.py` holds the tools and asks before each change.

### The Coder: `coder/coder.py`

Works in one project folder. Pronto's code runs the job (look, plan, do, prove, fix, review, report) and gives the model one small step at a time in a fresh conversation. Limits are at the top of the file: six steps, 16 model replies per step, three fixes. Choosing the folder is the permission to edit files in it. Commands that can't run in the sandbox ask first. [Guide](CODER.md)

### The sandbox: `coder/sandbox.py`

Runs code the model wrote in a Windows AppContainer, the isolation that Store apps get: one folder, no network, and limits on memory and time through a job object. Files are copied in. If Windows can't isolate the code, it isn't run.

### Agents: `agents/swarm.py`, `agents/computer_use.py`, `agents/howto.py`

The planner makes up to 12 tasks. Independent ones run at the same time, in up to six browser workers across three jobs, fewer when memory, processor or battery is short. Each worker drives its own page through Playwright, so it doesn't use your mouse. One desktop agent at a time uses the real mouse and keyboard, and waits while you do. Pages that send, buy or delete are blocked. [Guide](AGENT_WORKSPACE.md)

### Memory, library and skills

- `memory/memory_engine.py` stores facts and summaries in SQLite with embeddings. A background pass merges repeats and replaces what changed.
- `memory/library.py` indexes the folders you add. It searches by words (SQLite FTS5) and by meaning (embeddings), then merges the two rankings.
- `tools/skills.py` reads `SKILL.md` guides. It scans them for known bad patterns and offers one when its description is close to the request. [Guide](SKILLS.md)
- `tools/skill_library.py` checks and downloads the skills in `library/`, holds a skill to its stated needs, and has the film tool. `ui/skill_library_ui.py` is the page. `scripts/build_library.py` writes the list and the website page.
- `tools/skills_online.py` searches ClawHub, checks one skill in memory and adds its text with the needs the user ticked. `skill_library.py` holds it to them.
- `memory/past_jobs.py` keeps which step failed and what worked instead, written by code, not by the model.

### Safety

- `safety/safety_gate.py` and `tools/pc_tools.py` ask for approval, record what was done and keep copies for undo. Text from web pages, files and servers is marked as coming from outside and can't stand in for your approval. This idea comes from [CaMeL](https://arxiv.org/abs/2503.18813), but Pronto doesn't implement that design.
- `safety/net_policy.py` refuses connections through a Python audit hook, so a module that forgets to ask is covered too. An administrator's file is stronger than Locked down mode, which is stronger than the user's switch. If the policy can't be read, Pronto is offline. [Guide](OFFLINE_AND_ADMIN.md)
- `safety/vault.py` encrypts saved logins with Windows DPAPI. They never reach a model, a log or an export.
- `tools/mcp_oauth.py` signs in to services in your own browser (OAuth 2.1 with PKCE).

The [threat model](THREAT_MODEL_AND_CONTROLS.md) lists what this doesn't cover.

### Models: `models/ollama_client.py`, `models/cloud_brain.py`, `models/fit.py`, `models/hw_setup.py`

`models/hw_setup.py` profiles the PC and suggests a model. `models/fit.py` notices when a crowded graphics card makes replies fail or crawl, tries the processor and keeps the faster one. `system/resource_monitor.py` makes room when another program needs the graphics card. `models/cloud_brain.py` is the optional cloud model. Requests with pictures never go to it. [Self-fitting](SELF_FITTING.md)

### Voice: `voice/audio_io.py`, `voice/voiceprint.py`

Silero finds speech, faster-whisper writes it down, and Pronto looks for the wake phrase in that text. Piper speaks on the processor. F5-TTS, the cloned voice, is optional.

### Experimental or separate

- `orchestrator/` and `safety/regulated_pipeline.py` are libraries with tests. The app doesn't use them, except for a switch marked experimental in **Tools & MCP**.
- `media/publish.py` is a tool of the maintainer.

## Optional setups

**Cloned voice.** Needs an NVIDIA graphics card and several GB. In a source install:

```powershell
uv pip install -r requirements/full.txt --system-certs --index-strategy unsafe-best-match
```

**Video.** Needs ComfyUI, the Wan 2.2 files (`scripts/install_wan.py`), FFmpeg and an NVIDIA graphics card. The code expects the maintainer's folder layout in places, so plan for some work. Original videos are always rendered at 60 seconds, also when you ask for a shorter one. See [Wan video](../skills/wan-video/SKILL.md) and, for replacing a person in a clip, [Openjutsu](../skills/openjutsu-swap/SKILL.md).

**Phone.** Needs Tailscale. [Guide](PHONE_CHAT.md)

**Settings by environment variable.** [`config.py`](../openpronto/config.py) lists them: models, audio devices, voice, wake phrase and more. Names start with `PRONTO_`. Names from before the app was renamed, with `BUDDY_` or `JARVIS_`, still work.

## Run from source

Install [Ollama](https://ollama.com) and [uv](https://docs.astral.sh/uv/), then:

```powershell
uv venv .venv --python 3.11
uv pip install -r requirements/core.txt --python .venv\Scripts\python.exe
powershell -ExecutionPolicy Bypass -File scripts\setup_ollama.ps1
.venv\Scripts\python.exe main.py
```

`setup_ollama.ps1` sets Ollama options for your Windows account and downloads models, so read it first. It closes and restarts Ollama and downloads `qwen3-vl:8b-instruct`, about 6 GB, which is too big for a small PC. There, run `ollama pull qwen2.5:1.5b` and `ollama pull nomic-embed-text` instead.

This gives you chat and files. For voice and the other modules use `Install-OpenPronto.bat`, which does all of this with questions.

## Performance

Measured on one PC: Windows 11, NVIDIA RTX 4070 Ti SUPER with 16 GB, Python 3.11. These come from development logs, not from a controlled test, and say nothing about other hardware.

| What | Samples | Median | 90% within |
| --- | ---: | ---: | ---: |
| Start of a turn to the first sentence queued for speech | 100 | 614 ms | 1,647 ms |
| Writing down 3 to 5 seconds of speech | 29 | 371 ms | 473 ms |
| Loading speech recognition | 63 | 2.6 s | 4.2 s |
| Loading the cloned voice | 57 | 3.2 s | 6.7 s |
| Loading the chat model | 58 | 10.7 s | 17.4 s |

The first row leaves out recording, speech synthesis and playback. While idle with the chat model loaded, Pronto used about 1.7% of one processor core and 2,350 MB of memory in one session.

## Tests

First install what the tests need: see [CONTRIBUTING.md](../CONTRIBUTING.md).

```powershell
.venv\Scripts\python.exe scripts\run_tests_parallel.py
.venv\Scripts\python.exe scripts\verify_offline.py
```

GitHub runs both for every build, then installs, opens and uninstalls Pronto on a clean Windows machine. Neither uses a model. The [benchmarks](../benchmarks/README.md) do, and [scripts](../scripts/README.md) has checks to run by hand. Word error rate, false accepts of the voice filter and the accuracy of screen understanding are not measured yet.

## Open work

- Sign the installer, and let an update roll back.
- Test on real PCs with 8 GB of memory and without a graphics card.
- Make the feature switches turn the code off. Today they save a preference.
- Remove keys and passwords from text before it goes to a cloud model.
- Use one approval gate for browser and desktop agents too.
- Shut down, restart and sleep from the phone are a dry run only.
