# BuddyAI

**A free AI assistant that runs on your own Windows PC.** Talk or type to a local model, ask about your screen, or give Buddy a task to do on your desktop.

[![Build](https://github.com/pranavsaigandikota/BuddyAI/actions/workflows/build-installer.yml/badge.svg?branch=main)](https://github.com/pranavsaigandikota/BuddyAI/actions/workflows/build-installer.yml)
[![Release](https://img.shields.io/github/v/release/pranavsaigandikota/BuddyAI)](https://github.com/pranavsaigandikota/BuddyAI/releases/latest)
[![MIT licence](https://img.shields.io/github/license/pranavsaigandikota/BuddyAI)](LICENSE)

**[Download for Windows](https://github.com/pranavsaigandikota/BuddyAI/releases/latest/download/BuddySetup.exe)** · [Website](https://pranavsaig.dev/BuddyAI/) · [First steps](#your-first-five-minutes) · [Low-end PC setup](#on-a-low-end-pc) · [Troubleshooting](#troubleshooting) · [Technical guide](TECHNICAL.md)

[![Illustrated intro: Buddy explains an error, researches with helpers, and quizzes from notes](docs/buddy-intro.gif)](https://pranavsaig.dev/BuddyAI/#film)

*An illustrated intro. [Watch it with sound](https://pranavsaig.dev/BuddyAI/#film), 44 seconds. This is the real app:*

![Buddy planning a movie night in a chat, running on this PC](docs/buddy-chat.png)

## Why Buddy

- **Offline you can check.** Turn on offline mode, then run one command that tries [15 ways out](#keep-it-offline-and-check-that-it-is) and fails if any gets through.
- **Honest about small models.** We publish [how often each one fails](#how-well-small-models-do) at everyday file tasks, and you can run the same test on your PC.
- **Fits itself to your PC.** Buddy can test the models you have on real tasks and [pick the best one](#bigger-models-without-a-graphics-card).
- **Asks first, in plain words.** A change waits for your approval and names the files it touches, such as "Move these 4 files into Pictures". Many file changes can be undone.
- **Checks its own work.** After a file job Buddy looks at what is really on disk before answering, and says **Not done** when a step failed.

There is no BuddyAI subscription. Optional online services may require an account or charge for usage. [How Buddy compares with other projects](docs/POSITIONING.md)

## Get started

**You need:** Windows 10 or 11, an internet connection for setup, and about 8 GB of memory or more. A graphics card is optional.

1. Download and run **BuddySetup.exe**. The installer is not signed yet, so Windows may warn about an unknown publisher. If you trust this project, choose **More info → Run anyway**.
2. Leave **Finish setting up Buddy AI** ticked. A setup window installs Ollama and Python if they are missing, then the voice and coding modules and two small models. This can take several minutes. Ollama settings you chose yourself are kept.
3. Buddy opens when setup is done. Choose a local model. **Tools & MCP → Benchmark PC & recommend** can help you pick one for your hardware.
4. Type a question, use push-to-talk, or say your configured wake phrase.

**If setup fails,** it says why. Fix the problem, such as a lost connection, then open **Buddy AI** again to finish. The details are in `logs\setup.log` inside the install folder, normally `%LOCALAPPDATA%\BuddyAI`.

**To uninstall,** use **Windows Settings → Apps → Buddy AI**. It asks before deleting your chats and settings, or the models Buddy downloaded. Ollama stays, because other programs may use it.

**From source:** extract the [ZIP](https://github.com/pranavsaigandikota/BuddyAI/archive/refs/heads/main.zip) and run **Install-Buddy.bat**, which also lets you choose modules. This has the newest changes, which can be ahead of the released installer.

Windows is the supported desktop release. We have used it on one PC so far, and every build is installed and opened on a clean Windows machine. Please [report problems](https://github.com/pranavsaigandikota/BuddyAI/issues). macOS support is in development.

## Your first five minutes

Nothing to learn first. Open Buddy and type one of these, or press **Ctrl+Alt+Space** and say it:

| Try this | What happens |
| --- | --- |
| *What can you do?* | Buddy tells you what it can help with. |
| *Make a file called shopping.txt with milk, eggs and bread* | The file appears in **Documents → BuddyAI Workspace**. |
| *Add butter to shopping.txt* | Buddy shows the change and waits for your click, because the file already exists. |
| *Read this and explain it simply*, with a file attached | You get a short explanation. Nothing is uploaded with a local model. |
| *Diagnose yourself* | Buddy checks its own setup. Good first step when something is off. |

Three things worth knowing:

- **Buddy asks before it changes something.** The question shows the exact command, file or address. If you don't recognise it, say no.
- **Small models get things wrong.** Check important answers, and pick a bigger model if your PC can run one.
- **You can always stop it** with **Ctrl+Alt+X**, and undo recorded file changes under **History**.

## On a low-end PC

You can start with text chat on the CPU. Add voice, vision, and other modules as you need them.

| If you want… | Start here |
| --- | --- |
| Fast responses on an older PC | Try **Qwen2.5 0.5B**, about a 0.4 GB download, for chat. With 8 GB of system RAM, Buddy suggests **Qwen2.5 1.5B**, about 1 GB. Both often fail at file tasks, so check their work. **Qwen2.5 3B** does better but is slower without a GPU. |
| A slow PC and a faster one at home | Run Ollama on the faster PC and set `BUDDY_OLLAMA_HOST=http://<its address>:11434` on the slow one. Ollama has no password, so do this only on a network you trust. |
| Voice without a dedicated GPU | Install the **Voice** module. Buddy can use **Whisper base.en** for English transcription on the CPU and **Piper** for spoken replies. In voice chat, speaking can interrupt Buddy. Headphones can help if it hears its own playback. |
| A lighter workload | Leave **Think** off for everyday questions and install only the modules you use. The sidebar shows memory use and has **Pause**. Buddy can reduce its workload under resource pressure. |
| Screen help or desktop control | Screen images need a vision-capable model. If you have one installed, Buddy switches to it for that question and then switches back. Desktop cursor work also needs compatible tools and is more demanding than chat. Use **Computer → Senses** to turn off screen awareness if you mainly want chat. |

## Keep it offline, and check that it is

Turn on **Settings → Offline mode** and Buddy refuses every connection beyond your PC, except to hosts you trust. An administrator can [enforce it](docs/OFFLINE_AND_ADMIN.md) for a managed PC, and a mistake in that file keeps Buddy offline. From a source install, check it yourself in a few seconds:

```powershell
.venv\Scripts\python.exe scripts\verify_offline.py
```

The check tries 15 ways out, such as web requests, DNS, PowerShell and a model download. It also confirms that local models stay reachable and that the refusals were recorded, which makes 17 checks. It fails if anything that should be refused gets through. Offline mode covers Buddy and the programs it starts, not Ollama itself. The guide lists the [limits](docs/OFFLINE_AND_ADMIN.md#what-this-does-not-cover).

## How well small models do

We gave local models 12 kinds of everyday file task, such as renaming files or finding a setting, and checked the files afterwards:

| Model | Runs on | Tasks passed | Typical time per task |
| --- | --- | ---: | ---: |
| Qwen3 4B | GPU | 79% (19 of 24) | 14 s |
| Qwen2.5 3B | GPU | 46% (22 of 48) | 1 s |
| Qwen2.5 3B | 4 CPU threads, no GPU | 54% (13 of 24) | 10 s |
| Qwen2.5 1.5B | 4 CPU threads, no GPU | 21% (5 of 24) | 5 s |

Small models still make mistakes, so read each approval before you accept it. These runs used one fast desktop PC, so expect slower times on an older one. Adding more agents did not help, so Buddy uses one.

**Ten everyday jobs, start to finish:** tidy a messy folder, turn receipts into a spreadsheet, find a password in old notes, change a game setting, rename holiday photos, clear junk files, pull the key facts out of a lease, report free disk space, compare two phone plans and update a to-do list. Each was typed in plain words, run three times through the real window with Qwen3-VL 8B, and checked on disk.

| Version | Runs passed |
| --- | ---: |
| v0.3.0 | 14 of 30 |
| v0.3.1 | 28 of 30 |

The failures showed us what to fix. Buddy now reads PDF and Word files in every install, has exact tools for sums, disk space and folder sizes, keeps going when a long job needs more steps, and looks at the result on disk before it says "done". If a step failed, the answer says **Not done** and names it. The receipts job still goes wrong about half the time (3 of our last 6 tries): the model leaves the two PDF receipts out of the spreadsheet. Once it also put a picture with the documents and said all was well. We kept fixing things until most of these ten passed, so they are not a fair test of new jobs; the file tasks above are.

**Different kinds of questions:** 21 everyday prompts cover chat, sums, memory, writing, code, spreadsheets, files, pictures, admitting what it can't know, and ignoring orders hidden in a file.

| Model | Runs on | Passed | Typical time |
| --- | --- | ---: | ---: |
| Gemma 4 12B | GPU | 98% (41 of 42) | 3 s |
| Qwen3-VL 8B | GPU | 93% (98 of 105) | 1 s |

These prompts are easier than the file tasks above. The 8B model's failures were code fixes it explained but didn't save, a changed plan it misread, and one wrong sum.

**Longer jobs:** on [LRAB](https://github.com/Mingbird/Mingbird-agent), a public benchmark of 18 long file and coding jobs, Buddy scored **0.943** out of 1 with Qwen3.5 4B on a graphics card. The published scores for other tools are 0.968 for Mingbird, whose authors made the benchmark, then 0.893, 0.718, 0.632 and 0.150. This was one run on our PC, and we did not rerun the other tools.

[Method, raw results and how to run it on your PC](benchmarks/README.md)

## Bigger models without a graphics card

Buddy can test the models you have on real file tasks and pick the best one for your PC. If the model engine stops because the graphics card is full, Buddy moves the model to the processor and tries again.

On our fast desktop with the graphics card unused, **gpt-oss 20B** passed 11 of 16 tasks it had not been tuned on, at about 19 seconds each. It needs about 13 GB of free memory, so it will not fit on an 8 GB PC. We have not tested a real low-end PC yet.

[How self-fitting works, and all results](docs/SELF_FITTING.md)

## What it does

- **Chat and voice.** Ask a question, get help writing or coding, customize the wake phrase and voice, or switch to **Think** for harder questions.
- **Talks like a person and remembers.** (New in v0.3.4.) Buddy answers first and keeps it short, follows a long conversation, and can pick up what you told it in earlier chats. When a chat gets long, the oldest part becomes short notes with your own words in them. The notes stay on your PC unless you turn on a cloud model. Turn them off or delete them under **Settings → Remember past chats**.
- **Quick commands with a check.** (New in v0.3.5.) “Close Spotify”, “open my downloads folder”, “search Google for ramen”, “remember that I prefer dark mode”. Buddy does these at once, without the AI model, and tells you when one didn’t work.
- **Jobs on your files and PC.** “Tidy my Downloads folder”, “rename these photos”, “what is filling up drive C?”, “which plan is cheaper over two years?” Buddy moves, renames, reads (PDF and Word too), edits and adds up, and asks before each change.
- **Plans, then checks its work.** (New in v0.3.2.) For a file job with several steps, Buddy plans first, does the work, then compares the folder with your request. If something is missing it tries again, twice at most, and otherwise tells you what is not done. A passed check is not a guarantee: [what we measured](benchmarks/README.md#plan-check-do-verify). Switch it off under **Tools & MCP** if you prefer speed.
- **Choose where models are installed.** AI models are large. Under **Tools & MCP → Where models are installed → Change…**, pick a drive or folder; each drive shows its free space. Buddy can copy the models you have, checks every copied file, and never deletes the old ones. Ollama keeps all models in one place, so the choice is for every model.
- **Desktop and web tasks.** Say “Use your cursor to open Notepad” to request visible desktop control. Buddy asks for missing details before starting an incomplete cursor request. It can also assign web research to browser agents.
- **Bots and routines.** Create bots with their own instructions and chats. Under **Routines → New routine**, assign scheduled work to a bot. Keep Buddy running so it can dispatch the routine.
- **Files and study.** Work with local files, and study from supported documents.
- **Your mail and other services.** Under **Tools & MCP**, press **Connect** next to Gmail, Notion, Linear or Vercel and sign in on their own page. Then ask “any unread mail?” or “write a reply to Ana”. Buddy reads without asking, and asks before it changes anything. In Gmail it writes drafts and can't send: you press Send. [Setting up Gmail](#connect-gmail) takes a few minutes, because Google wants you to register your own copy of Buddy. (New in v0.3.2.) You can also add any other MCP server by its address or command.
- **Chat history and file undo.** Right-click a message to edit it or rewind the conversation. **History** restores chat backups and offers undo for recorded file changes. File undo stops if a file has changed since Buddy's action. Deleting a whole folder always asks, even after **Approve all**.
- **Optional extras.** Connect a phone through Tailscale, choose the built-in demo voice or import a clip of your own voice (both need an NVIDIA graphics card and [extra setup](TECHNICAL.md)), or review a video proposal before rendering. Video requires a separately configured runtime and models.

**Buddy doesn't hear you?** Ask it *“Why can't you hear me?”*, or open **Settings → Microphone**. A bar shows what Buddy hears, you can pick a microphone, and **Find my mic** tries each one while you talk. On Automatic, Buddy leaves a microphone that is completely silent.

Press **Ctrl+Alt+J** to show or hide Buddy, **Ctrl+Alt+M** to mute the microphone, **Ctrl+Alt+Space** for push-to-talk, or **Ctrl+Alt+X** to stop. Ask **“Diagnose yourself”** to check Ollama and the active model's capabilities.

Local chat and voice can run on your PC. Web research and optional cloud models contact external services. Control screen and camera access under **Computer → Senses**.

The demo voice in `assets/voices` was made with AI and is not a recording of a real person. Only import a voice that is yours, or whose owner agreed.

## Connect Gmail

> New in v0.3.2, so update Buddy first if yours is older.

Google lets an app read mail only if somebody registered it. Buddy has no server and no company behind it, so you register your own copy. It is free and you do it once.

1. In Buddy, open **Tools & MCP**, find **Gmail** and press **Connect**.
2. Press **Open Google's setup page** and sign in with the account whose mail you want. Keep **Desktop app**, accept Google's terms, and press **Continue**.
3. Download the client file. Its name ends in `.json`.
4. Back in Buddy, press **Choose the file…** and pick it. Google's sign-in page opens. Google warns that it hasn't verified the app; that app is yours. Afterwards you can delete the downloaded file: Buddy keeps its own encrypted copy.

Then try: “Do I have unread mail?”, “How much is my power bill? It's in my email.”, or “Reply to Ana's email: Friday works.”

**What Buddy can do:** search and read mail, write and change drafts, add and remove labels, and move a conversation to Trash. It asks before every change. It can't send or delete for good.

**Where your mail goes:** from Google to your PC, and to the model that answers. With a local model it stays on your PC. If you turned on a cloud model, that service sees the mail Buddy reads. Your sign-in is encrypted for your Windows account. To disconnect, remove Gmail under **Tools & MCP**, and take away access in your [Google account](https://myaccount.google.com/connections).

## Troubleshooting

Click a problem to see the fix.

<details>
<summary><b>Windows warns about an unknown publisher</b></summary>

The installer isn't signed yet. If you downloaded it from [this project's releases](https://github.com/pranavsaigandikota/BuddyAI/releases/latest) and trust it, choose **More info → Run anyway**. Each release lists SHA-256 checksums you can compare.

</details>

<details>
<summary><b>Norton blocks setup, or Buddy opens and closes after a minute</b></summary>

Norton can run new, unsigned programs in a sandbox, a separate copy of your PC, before it trusts them. We saw this with Norton 360 on one PC:

- **Setup seems to run, but nothing is installed,** or Windows says "Access is denied". Running `BuddySetup.exe` again later worked for us.
- **Buddy opens, closes after about a minute, then opens again.** The first window is Norton's temporary copy, so chats you type there are lost. Use the second one.

If you downloaded Buddy from [this project's releases](https://github.com/pranavsaigandikota/BuddyAI/releases/latest) and trust it, add an exception in Norton's settings for this one file, with your own Windows user name:

`C:\Users\YOUR-NAME\AppData\Local\BuddyAI\BuddyAI.exe`

Norton then checks that file less strictly. Leave Norton itself on.

</details>

<details>
<summary><b>Setup fails or stops halfway</b></summary>

It says why. Fix that, for example a lost connection, then open **Buddy AI** again and setup carries on. The details are in `%LOCALAPPDATA%\BuddyAI\logs\setup.log`.

</details>

<details>
<summary><b>Buddy doesn't answer, or says it can't reach the model</b></summary>

1. Check that Ollama is running. Its icon is in the tray, or open it from the Start menu.
2. Open **Tools & MCP** and check that a model is downloaded. **Benchmark PC & recommend** can pick one.
3. Type **“Diagnose yourself”** to Buddy. It checks Ollama and the model.

</details>

<details>
<summary><b>Replies are very slow</b></summary>

- Turn **Think** off for everyday questions.
- Pick a smaller model. See [On a low-end PC](#on-a-low-end-pc).
- Close games and other programs that use the graphics card. The sidebar shows memory use.

</details>

<details>
<summary><b>Buddy doesn't hear me</b></summary>

Ask **“Why can't you hear me?”**, or open **Settings → Microphone**. The bar should move while you talk. **Find my mic** tries each microphone. Press **Ctrl+Alt+M** in case the microphone is muted, and use **Ctrl+Alt+Space** to talk without the wake phrase.

</details>

<details>
<summary><b>The Buddy window is gone</b></summary>

Buddy keeps running in the tray. Press **Ctrl+Alt+J** to bring it back.

</details>

<details>
<summary><b>Buddy is doing something I don't want</b></summary>

Press **Ctrl+Alt+X** to stop everything. **History** can undo recorded file changes, unless the file changed again afterwards.

</details>

<details>
<summary><b>Buddy can't see my screen</b></summary>

Turn on **Computer → Senses → Screen awareness**, and download a model that can see pictures. Buddy switches to it for that question.

</details>

<details>
<summary><b>A file task came out wrong</b></summary>

Small models make mistakes, and [the table](#how-well-small-models-do) shows how often. Use a larger model, give the full path, and ask for one change at a time.

</details>

<details>
<summary><b>The drive is full, or models are on the wrong drive</b></summary>

Open **Tools & MCP → Where models are installed → Change…** and choose another drive. Leave **Copy the models I have** ticked so you don't download them again. Ollama restarts, and your old folder stays until you delete it yourself. An external drive works, but models load more slowly, and it has to be plugged in. If it isn't, Buddy starts without those models and finds them again after you plug it in and restart Buddy.

</details>

<details>
<summary><b>Gmail or another service asks me to sign in again</b></summary>

Open **Tools & MCP**, find the service under **Connected MCP servers** and press **Sign in**. If Gmail does this every week, your Google project is still in testing, and Google ends such sign-ins after seven days. In [Google Cloud](https://console.cloud.google.com/auth/audience), open **Audience** and press **Publish app**. It stays yours alone; you don't need Google's review for your own account.

</details>

<details>
<summary><b>Something else</b></summary>

[Report it](https://github.com/pranavsaigandikota/BuddyAI/issues/new/choose) with your Buddy version, your model, and the files from `%LOCALAPPDATA%\BuddyAI\logs`. Remove anything private first.

</details>

## Help out

Found a bug or have an idea? [Open an issue](https://github.com/pranavsaigandikota/BuddyAI/issues/new/choose). To change the code, start with [CONTRIBUTING.md](CONTRIBUTING.md). If Buddy is useful to you, a star helps other people find it.

See the [Technical guide](TECHNICAL.md) for architecture, benchmarks, developer setup, and release checks. Released under the [MIT License](LICENSE).
