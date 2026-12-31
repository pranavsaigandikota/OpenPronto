<img src="assets/openpronto.png" width="112" alt="Pronto, a tan face with mint ears">

# OpenPronto

**An AI team for the PC you already have.** Tell Pronto what you need in plain words. It compares contracts, turns receipts into a spreadsheet, sorts your files, fixes code, and sends out up to six helpers that research at the same time, each with its own cursor. It's free, it needs no account, and with a local model your files stay on your PC.

**Fast answers, and right ones.** Without a graphics card, we cut the wait for the first words from 20 seconds to 3, with the same model. On ten everyday jobs we tuned it on, runs passed went from 14 of 30 to 30 of 30, also with the same model. With a slightly larger one it passed 14 of 15 runs of coding jobs it had never seen. [How we measured, misses included](benchmarks/README.md)

**Next to the best-known agents.** We gave Pronto, Goose, NemoClaw, Hermes Agent and OpenClaw the same file jobs, with the same model on the same PC. On the newest 20 jobs, written after the last change to Pronto, it got 17 right in 177 seconds, and the others 14 or 15 in 195 to 344. On the newest 120 it got 102, the others 84 to 96. [Every round, the lost ones included](docs/COMPARISON.md)

**It doesn't just say "done".** Pronto looks at your disk after a job and tells you when a step failed. It asks before risky changes, and many can be undone.

**Previously Buddy AI.** The app got its new name in version 0.5.0. If you had Buddy, updating keeps your chats, settings and models. The assistant you talk to is now called Pronto.

[![Build](https://github.com/pranavsaigandikota/OpenPronto/actions/workflows/build-installer.yml/badge.svg?branch=main)](https://github.com/pranavsaigandikota/OpenPronto/actions/workflows/build-installer.yml)
[![Release](https://img.shields.io/github/v/release/pranavsaigandikota/OpenPronto)](https://github.com/pranavsaigandikota/OpenPronto/releases/latest)
[![MIT licence](https://img.shields.io/github/license/pranavsaigandikota/OpenPronto)](LICENSE)

**[Download for Windows](https://github.com/pranavsaigandikota/OpenPronto/releases/latest/download/OpenProntoSetup.exe)** · [Website](https://pranavsaig.dev/OpenPronto/) · [What leaves your PC](#what-leaves-your-pc) · [Measurements](#how-well-small-models-do) · [Troubleshooting](#troubleshooting) · [How it is built](docs/TECHNICAL.md)

![A test fails, the Coder corrects one line and adds two tests, and all of them pass](docs/coder-demo.gif)

*A real run on one PC with an RTX 4070 Ti SUPER and Gemma 4 12B. Only the middle part is sped up, to twice the real speed.*

## Real jobs, on one PC

![Pronto compares two leases, lists what got worse for the tenant, and saves a polite reply to the landlord](docs/job-lease.png)

*"Compare the two leases, say what is worse for me, and write to the landlord." 12 seconds.*

| Twelve receipts, PDFs too, into a spreadsheet: 15 seconds | 1,200 orders: which product lost the most? 14 seconds |
| --- | --- |
| ![A list of what was spent at each shop, and the total](docs/job-receipts.png) | ![Desks in the West region, with the revenue of both quarters](docs/job-sales.png) |
| **Hours and a client's details into a finished invoice: 16 seconds** | **Four helpers look up four apps at once** |
| ![The invoice's lines, VAT and total](docs/job-invoice.png) | ![Four browser windows, each with a cursor of its own colour](docs/four-cursors.png) |

*Gemma 4 12B on an RTX 4070 Ti SUPER, with made-up files. A script checked the four file jobs on disk. The four helpers used Qwen3-VL 8B. One website didn't open for them, and Pronto said so.*

## What it does

- **Chat and voice.** It follows a long conversation and can pick up what you told it in earlier chats. Speech works without a graphics card.
- **Jobs on your files.** "Tidy my Downloads folder", "what is filling up drive C?" Outside its workspace and the folders you allowed, it shows each change and waits for your click. Afterwards it looks at what is really on disk, and says **Not done** when a step failed.
- **[The Coder](docs/CODER.md).** Choose a project folder and say what to fix or build. It edits, runs your tests and tries to fix what fails. It doesn't ask before each edit. Say **undo** to take back the last job.
- **Long chats and long files.** Pronto finds what was said hundreds of messages ago and reads a contract far longer than the model's memory, on your PC.
- **Your own documents.** Add folders under **Tools & MCP → Your library** and ask what your notes say.
- **Desktop and web.** It can use your apps with its own cursor. Browser helpers each get their own window and cursor, so your mouse stays free. They come with the browser add-on, which you choose during setup or add later in **Settings**.
- **[From your phone](docs/PHONE_CHAT.md).** Message Pronto through Telegram for free. Only the phone you link can write to it, no port is opened on your PC, and commands and mail still have to be approved at the PC.
- **Logins.** "Remember my GitHub login" saves it encrypted on your PC. The model never sees the password.
- **47 ready-made connections,** from [Gmail](docs/GMAIL.md) and Google Calendar to Todoist, Jira and Home Assistant, plus any other MCP server. In Gmail it writes drafts, and you press Send. Gmail is well used; [most of the others are new and untried](docs/CONNECTIONS.md#what-we-really-tried).
- **[Skills](docs/SKILLS.md) and routines.** Add guides for kinds of tasks from the [library](https://pranavsaig.dev/OpenPronto/skills/), from [ClawHub](docs/SKILLS.md), or [write your own](docs/MAKE_A_SKILL.md). Or let Pronto act on a schedule or when a file arrives.
- **Code in a sandbox.** Small programs Pronto writes run without internet and without access to your files, except copies of the ones they need.
- **Big models on a normal PC.** A model that doesn't fit on your graphics card also uses the PC's normal memory. Pronto measures which settings suit it. An 80-billion-parameter model answered a long request in 6.4 seconds on a 16 GB card with 64 GB of memory, and not in 17. [How we measured](benchmarks/README.md#models-larger-than-the-graphics-card)
- **Without a graphics card.** The processor-only setting keeps every request off the card, for PCs without one or while you play.
- **Encrypted on your PC.** Chats, memory and past jobs open only with your Windows account.
- **Activity and undo.** See every step, tool call and changed line. Many file changes can be undone under **History**.
- **Rewind, fork, carry on.** Take a chat back to any message, with its file changes, or fork it there into a new one. A job that a crash cut off can be carried on.

[How Pronto compares with other projects](docs/COMPARISON.md), and when to choose something else.

## Install

**You need** Windows 10 or 11, internet for setup, about 8 GB of memory or more, and about 8 GB of free disk space. Bigger models need more. We have tested on one fast desktop, not yet on an 8 GB or 16 GB laptop. A graphics card is optional, but it makes a big difference.

1. Download and run **OpenProntoSetup.exe**. The installer is not signed yet, so Windows may warn about an unknown publisher. If you trust this project, choose **More info → Run anyway**.
2. Leave **Finish setting up OpenPronto** ticked. Choose the add-ons you want, such as voice, coding or the browser. Setup installs Ollama and Python if they are missing, then the add-ons and small models. This can take several minutes.
3. Pronto opens with one window that suggests a model for your PC. Press **Install & use**: the small one that comes with setup is only good for chat. You can change it later under **Tools & MCP → Benchmark PC & recommend**.

To uninstall, use **Windows Settings → Apps → OpenPronto**. It asks before it deletes your chats or the models it downloaded.

**From source:** extract the [ZIP](https://github.com/pranavsaigandikota/OpenPronto/archive/refs/heads/main.zip) and run **Install-OpenPronto.bat**, or follow the [developer setup](docs/TECHNICAL.md#run-from-source). The Mac installer in this repository is in development and not ready to use.

## Your first five minutes

Type one of these, or press **Ctrl+Alt+Space** and say it:

| Try this | What happens |
| --- | --- |
| *Make a file called shopping.txt with milk, eggs and bread* | The file appears in **Documents → OpenPronto Workspace**. |
| *Add butter to shopping.txt* | The line is added and the rest of the file stays. **History** can take it back. |
| *Read this and explain it simply*, with a file attached | You get a short explanation. |
| *Diagnose yourself* | Pronto checks its own setup. |

**Ctrl+Alt+J** shows or hides Pronto, **Ctrl+Alt+M** mutes the microphone, and **Ctrl+Alt+X** stops everything. If you don't recognise a command Pronto asks about, say no. On an older PC, see the [low-end guide](docs/LOW_END_PC.md).

## In a terminal

Pronto also works without its window:

```powershell
openpronto ask "what is a symlink?"
type log.txt | openpronto ask "what went wrong?"
openpronto do "make a file called shopping.txt with milk and eggs"
openpronto code C:\path\to\project "fix the failing test"
openpronto undo
```

It asks before the same steps as the window. When nobody can answer, the answer is no. If you don't have the `openpronto` command, run `.venv\Scripts\python.exe main.py ask "..."` in Pronto's folder. [All commands](docs/TERMINAL.md).

## What it may touch

| | |
| --- | --- |
| Changes files without asking | In its workspace and in folders you allowed for changes, if the change can be undone |
| Asks first | Every other place. Deleting, replacing a whole file, commands and sending ask everywhere. |
| Stays closed, even after a yes | Windows, installed programs, startup folders, browser profiles, keys, saved passwords and Pronto's own data |
| Runs in a sandbox | Code Pronto writes: no internet and none of your files, except copies of the ones it needs |

**A command you approve is not walled in.** It runs with your own rights. Pronto refuses commands it recognises as harmful, but one can be written to get around that, so read each one. We attacked these rules ourselves and fixed what we found. [What is closed and what isn't](docs/THREAT_MODEL_AND_CONTROLS.md#your-files)

## What leaves your PC

With a local model, your chats, files and voice stay on your PC. Pronto connects to other computers only for this:

| What | When |
| --- | --- |
| Your messages, matching notes and tool results, to a cloud model | Only if you add a key and switch one on. Chats with text from your files, mail, notes or services stay on this PC unless you change that. Pictures and the background description of your screen are never sent. |
| Search words and page visits, to search engines and websites | When you ask for something from the web, or an agent looks up how to do its step |
| The main words of a question about the world, to Wikipedia | Only if you switch on **Settings → Look facts up on Wikipedia** |
| The name of a town, to Open-Meteo | When you ask about the weather there |
| Search words for picture references, to Google Images | At most three per video job, if you set up video |
| Downloads of models, voices and Python packages | At setup, or when you add something |
| What you ask of a connected service or MCP server | Only for servers you add |
| Messages between you and Pronto, through Telegram, which can read them | Only if you link your phone |
| The phone page, over your own Tailscale network | Only if you switch it on |
| Signals to Govee lights and to wake a PC, on your home network | Pronto looks for lights unless you turn that off in the tray menu |
| Whatever a command does | Only after you approve it |

By default Pronto accepts requests from your own PC only. Linking a phone through Telegram adds that one account and opens no port. To use the phone page instead, you turn off **Settings → Requests from this PC only**. The [privacy policy](docs/PRIVACY_POLICY.md) has the full list and says what is stored.

## Keep it offline, and check that it is

Turn on **Settings → Offline mode** and Pronto refuses every connection beyond your PC, except to hosts you trust. An administrator can [enforce it](docs/OFFLINE_AND_ADMIN.md). From a source install, check it yourself:

```powershell
.venv\Scripts\python.exe scripts\verify_offline.py
```

It tries 15 ways out, such as web requests, DNS, PowerShell and a model download, and fails if any gets through. Offline mode covers Pronto and the programs it starts, not Ollama itself. [Limits](docs/OFFLINE_AND_ADMIN.md#what-this-does-not-cover)

## How well small models do

Small local models get things wrong. We measured how often, on one fast desktop PC with an RTX 4070 Ti SUPER. Expect slower times on an older one.

**12 kinds of everyday file task,** such as renaming files or finding a setting, checked on disk:

| Model | Runs on | Tasks passed | Typical time |
| --- | --- | ---: | ---: |
| Qwen3 4B | Graphics card | 19 of 24 (79%) | 14 s |
| Qwen2.5 3B | Graphics card | 22 of 48 (46%) | 1 s |
| Qwen2.5 3B | 4 processor threads | 13 of 24 (54%) | 10 s |
| Qwen2.5 1.5B | 4 processor threads | 5 of 24 (21%) | 5 s |

**Everyday prompts** (21 of them when measured): chat, sums, writing, code, spreadsheets, pictures, and ignoring orders hidden in a file. These are easier.

| Model | Runs on | Passed | Typical time |
| --- | --- | ---: | ---: |
| Gemma 4 12B | Graphics card | 41 of 42 (98%) | 3 s |
| Qwen3-VL 8B | Graphics card | 98 of 105 (93%) | 1 s |

**Ten jobs from start to finish,** such as tidying a folder or turning receipts into a spreadsheet, three times each with Qwen3-VL 8B: 30 of 30 runs passed in 0.6.0, up from 14 in 0.3.0. We fixed Pronto until most of these passed, so this shows the fixes work, not how it does on new jobs. Rounds while we worked on 0.5.0 gave between 25 and 30.

**12 small coding jobs** with [the Coder](docs/CODER.md#what-we-measured), checked by a test the model never saw. Five of them were not used while we built it:

| Model | The five unseen jobs | All jobs right | Said it passes, but wrong | Typical time |
| --- | ---: | ---: | ---: | ---: |
| Gemma 4 12B | 14 of 15 | 35 of 36 | 1 | 24 s |
| Qwen3-VL 8B | 0 of 10 | 6 of 24 | 3 | 39 s |

**Longer jobs:** on [LRAB](https://github.com/Mingbird/Mingbird-agent), a public benchmark of 18 long file and coding jobs, Pronto scored 0.943 out of 1 with Qwen3.5 4B on a graphics card. That was one run. The published scores of other tools are 0.968 for Mingbird, whose authors made the benchmark, then 0.893, 0.718, 0.632 and 0.150. We did not rerun them, and they used a different model and PC, so this is not a ranking.

**Facts:** asked 20 questions from memory, Qwen3-VL 8B got 7 right. With **Look facts up on Wikipedia** on, it got 17. Asked about 15 things we had made up, it admitted not knowing 7 of them from memory, and 14 with look-ups. That was one run.

**Screen control:** 39 of 42 practice jobs with the real mouse and Gemma 4 12B. In two of the three misses it said it was done and wasn't. Browser agents and voice are not measured. [Method, raw results and how to run it on your PC](benchmarks/README.md)

## Troubleshooting

| Problem | Try this |
| --- | --- |
| Setup fails | The message names the step that failed, and the log says why: `%LOCALAPPDATA%\OpenPronto\logs\setup.log`. Fix that, then open **OpenPronto** again to finish. |
| Norton blocks Pronto, or it closes after a minute | [What to do](docs/TROUBLESHOOTING.md#norton-blocks-setup-or-pronto-opens-and-closes-after-a-minute) |
| No answer | Check that Ollama is running, then type "Diagnose yourself". |
| Slow replies | Turn **Think** off, pick a smaller model, and close programs that use the graphics card. |
| It doesn't hear you | **Settings → Microphone → Find my mic** |
| The window is gone | Press **Ctrl+Alt+J**. |

[Full troubleshooting guide](docs/TROUBLESHOOTING.md)

## Status

Pronto is young and has one maintainer. It has been used day to day on one PC, and every build is installed and opened on a fresh Windows machine at GitHub. It has not been tested on a real low-end PC, and nobody independent has reviewed its security. The [threat model](docs/THREAT_MODEL_AND_CONTROLS.md) says what it guards against and what it doesn't. [What changed](CHANGELOG.md)

## Help out

Found a bug or have an idea? [Open an issue](https://github.com/pranavsaigandikota/OpenPronto/issues/new/choose). To change the code, start with [CONTRIBUTING.md](CONTRIBUTING.md). If Pronto is useful to you, please star the repo: it helps other people find it.

## Licence

Pronto's own source code is under the [MIT License](LICENSE). The installed app also includes parts under the GPL, such as PyQt6 and the Piper voice engine, and some models and voices don't allow commercial use. [Third-party notices](docs/THIRD_PARTY_NOTICES.md) lists them. The demo voice was made with AI. Only import a voice that is yours, or whose owner agreed.
