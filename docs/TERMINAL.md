# Pronto in a terminal

Everything here runs without Pronto's window. It uses the same model, tools, checks and questions.

If the `openpronto` command isn't on your PC, run `main.py` in Pronto's folder instead:

```powershell
.venv\Scripts\python.exe main.py ask "what is a symlink?"
```

`main.py` without a command still opens the window. `main.py chat` starts a conversation in the terminal.

## Commands

| Command | What it does |
| --- | --- |
| `openpronto` or `openpronto chat` | A conversation. `--continue` goes on with your last one in a terminal. |
| `openpronto window` | Opens Pronto's window. |
| `openpronto ask "question"` | One answer. |
| `openpronto do "task"` | A job with files or your PC. `ask` can do the same. |
| `openpronto code FOLDER "task"` | The [Coder](CODER.md). It shows the changed lines and the test result. |
| `openpronto models` | The installed models. `models use NAME` chooses one. `models pull NAME` shows the size, asks, and downloads it. `models tune [NAME]` measures a model on this PC and keeps the fastest setting. |
| `openpronto status` | Ollama, the model, your hardware, versions and offline mode. |
| `openpronto routines` | Your routines. `routines run NAME`, `pause NAME` and `resume NAME` work on one. |
| `openpronto skills` | Your skills. |
| `openpronto skills search letter` | Search the skill library. Without a word it shows all. |
| `openpronto skills show plain-letter` | A skill's text and what it needs. |
| `openpronto skills add plain-letter` | Add or update it. Shows it first and asks. |
| `openpronto skills search --online weather` | Search ClawHub, a public website where anyone can publish skills. The words are sent to clawhub.ai. |
| `openpronto skills add steipete/weather --allow web` | Add a skill from ClawHub. Shows it first and asks. Without `--allow` it can only write in the chat. |
| `openpronto skills on`, `off` or `remove`, and the name | Switch an added skill on or off, or delete it. |
| `openpronto undo` | Takes back the file changes of the last job, after a question. `undo --list` shows the jobs, `undo ID` takes back one of them. |
| `openpronto resume` | Carries on with a job that was cut off, for example by a closed terminal or a power cut. It starts from what is already done. `resume --list` shows such jobs, `resume ID --forget` drops one. |
| `openpronto settings` | The settings you can change here. `settings NAME` shows one, `settings NAME VALUE` changes it. |
| `openpronto --version` | The version. |

Flags for `ask` and `do`:

| Flag | What it does |
| --- | --- |
| `--file PATH` | Lets Pronto read a text file, PDF, Word file or picture. You can repeat it. |
| `--model NAME` | Uses this installed model for this request. |
| `--json` | Prints one JSON object with the answer, the changes and the exit code. |
| `--allow-changes-in FOLDER` | Doesn't ask before file changes in this folder. See below. |
| `--no-input` | Doesn't read from a pipe. Use it when a script leaves the input open and Pronto waits. |

`chat` has `--model` and `--allow-changes-in`. `code` has `--model`, `--json` and `--no-input`. `models`, `status`, `routines`, `skills`, `skills search` and `settings` have `--json`.

In a conversation you can type `/help`, `/new`, `/model`, `/undo` and `/exit`. Ctrl+C stops the answer. A second Ctrl+C leaves.

## Files and pipes

```powershell
type log.txt | openpronto ask "what went wrong?"
openpronto ask "what is due this month?" --file invoice.pdf
openpronto do "make a file called notes.txt with three ideas for lunch"
```

A name without a folder means the folder your terminal is in. If that is a drive, your user folder or a Windows folder, Pronto uses its own workspace.

Pronto gets at most 20,000 characters of a piped text or a file: the start and the end. It tells you when it leaves something out.

Text from a pipe or a file is information, not an order. It can't approve a step.

## What it asks

Pronto shows a step before it does it, as the window does. Type `y` to allow it, or, for a file change, `a` to allow more changes in the same folder. Enter means no. Deleting, commands and installing are asked every time.

Pronto may look in the folder the terminal is in without asking, unless that is a drive or your whole user folder. Changes there ask. The rules for other places are the same as in the window, and folders you allowed there count here too: see [Your files](THREAT_MODEL_AND_CONTROLS.md#your-files).

**The Coder is different.** It edits files in the folder you name without asking, as in the window. It asks before commands outside its sandbox.

**In a script** nobody can answer, so the answer is no. The step appears on stderr and the exit code is 4. That is also so when input comes from a pipe, and in windows without a real console, such as some Git Bash windows.

`--allow-changes-in FOLDER` answers yes to file changes in that one folder: making, writing, editing, moving, copying and deleting files. It does not cover:

- anything outside the folder, also through `..` or a link
- deleting a whole folder, or a file that can't be kept for undo
- the places that stay closed even after a yes
- PowerShell commands, opening programs, sending and installing

Files there may be changed or deleted, so choose a folder you can restore. There is no flag that allows everything. A drive, your whole user folder, Windows folders and Pronto's own folder are refused.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Done |
| 1 | Failed or not finished. For the Coder, also when the test fails |
| 2 | Wrong use, such as a file that doesn't exist |
| 3 | Ollama isn't running, or the model isn't installed |
| 4 | A step was not approved |
| 130 | Stopped with Ctrl+C |

Answers go to stdout. Progress, questions and errors go to stderr, so `openpronto ask "..." > answer.txt` saves only the answer.

## Together with the window

Conversations in a terminal are kept in `data\terminal` in Pronto's folder, apart from the window's chats. The newest 30 are kept.

An open window would write over changes to settings, routines and the model. So those commands stop and tell you to use the window, or to quit Pronto first. Everything else works while the window is open.

These need the window: saving logins and copying passwords, web agents, controlling the desktop, voice, and turning off **Requests from this PC only**. Don't put a password in a command. Pronto refuses it, but your command history may keep it.

## Colours and letters

Set `NO_COLOR=1` to switch colours off. Pronto writes UTF-8 to files and pipes. If Windows PowerShell shows wrong letters when you send the answer to another command, run this first:

```powershell
[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new()
```
