# How Pronto compares with other projects

Many good projects run AI models on your own PC. This page is meant to help you choose, including when Pronto is the wrong choice.

**How we checked:** on 2026-12-23 and 2026-12-28 we read the README, documentation and release notes of the projects below, partly with an automated tool. We installed and tested four of them: OpenClaw, Hermes Agent, Goose and NemoClaw. We only read about the others. "Not found" means we didn't find it on those pages, so it may still exist. Projects change quickly: if something is wrong or out of date, please [tell us](https://github.com/pranavsaigandikota/OpenPronto/issues).

## Choose something else if

- **You use a Mac or Linux.** Pronto supports Windows only. Jan, LM Studio, AnythingLLM, Goose and others have finished builds.
- **You want a signed installer or a widely used product.** Several of these projects have both. Pronto has neither yet.
- **You want a chat server for a team.** Look at Open WebUI or LibreChat.
- **You mainly write code with a strong model.** Goose and OpenHands are built for that.

## When a local model is enough

A model on your PC doesn't replace the large cloud models in general. For some jobs it's enough, and we measured which, on one PC with an RTX 4070 Ti SUPER ([method and results](../benchmarks/README.md)):

| Job | Result | What that means |
| --- | --- | --- |
| Small coding jobs we had not used while building, Gemma 4 12B | 14 of 15 | Good for small fixes with a test to check them |
| The same jobs, Qwen3-VL 8B | 0 of 10 | Don't use a model this small for code |
| Facts from memory, Qwen3-VL 8B | 7 of 20 | Don't trust what a small model remembers |
| The same facts, with Wikipedia look-ups on | 17 of 20 | Better, but the wrong answers sound just as sure |

Use a cloud model for hard reasoning, large code bases and anything where a mistake is expensive. Use a local one for jobs you can check, for private files, and when you have no connection.

## Offline use, agents and measurements

| Project (version read) | Offline control | Agents | Published task results on modest hardware |
| --- | --- | --- | --- |
| Pronto (0.6.0) | A switch refuses connections beyond the PC, and an administrator can enforce it. A script tests it. It doesn't cover Ollama itself. | Up to six browser workers, a coding agent, routines | [Files, everyday jobs and prompts](../benchmarks/README.md) with 1.5B to 20B models, on one PC |
| [Atomic Agent](https://github.com/AtomicBot-ai/atomic-agent) (0.12.0) | [`network.offline`](https://github.com/AtomicBot-ai/atomic-agent/blob/50b410e/src/config/docs/user-defaults.md) refuses connections beyond the PC. Usage analytics are on by default, with an opt-out. | A planner with workers, and skills it learns after long tasks | [GAIA level 1](https://github.com/AtomicBot-ai/atomic-agent#benchmarks): 52.8% with a 9B model, 69.8% with a 35B model |
| [Open WebUI](https://github.com/open-webui/open-webui) (0.14.3) | [`OFFLINE_MODE`](https://docs.openwebui.com/tutorials/maintenance/offline-mode) stops updates and downloads. Its docs say other connections keep working. | Subagents, off by default | Not found |
| [Jan](https://github.com/janhq/jan) (0.8.8) | Runs offline; no switch that blocks connections found | Parallel subagents | Not found |
| [LM Studio](https://lmstudio.ai/docs/app/offline) (0.4.32) | Core works offline; no switch that blocks connections found | Not checked | Not found |
| [AnythingLLM](https://github.com/Mintplex-Labs/anything-llm) (1.21.0) | Telemetry opt-out | Agents and flows | Not found |
| [Goose](https://github.com/aaif-goose/goose) (1.64.0) | Telemetry opt-in; no switch that blocks connections found | Subagents | [Local models, March 2025](https://goose-docs.ai/blog/2025/03/31/goose-benchmark) |
| [OpenHands](https://github.com/OpenHands/OpenHands) (1.58.0) | Not found | Several agents at once | Not found; the local model it recommends needs 24 GB of graphics memory |

## Other abilities

| Ability | Pronto | Elsewhere |
| --- | --- | --- |
| Asks before it changes a file | Outside its workspace and the folders you allowed. In the Coder, choosing the project folder is the permission. | Common, for example in [Goose](https://goose-docs.ai/docs/guides/managing-tools/goose-permissions/) and [AnythingLLM](https://docs.anythingllm.com/agent/usage/file-system-agent) |
| Checks the files on disk after a job | Yes. [It still misses some mistakes.](../benchmarks/README.md#plan-check-do-verify) | Not found described |
| Gives the graphics card back when another program needs it | Yes | Not found |
| Controls Windows apps with mouse and keyboard, using a local model | Yes, with [results](../benchmarks/README.md#screen-control) from a practice app | [Open Interpreter](https://www.openinterpreter.com/), [Agent S](https://github.com/simular-ai/Agent-S) |
| Tool servers (MCP), scheduled work, phone access | Yes | Common |
| Picks a model for your hardware | From a table for your graphics card, plus a short speed test. [fit_check.py](SELF_FITTING.md) tests models on real tasks, but only from the command line. | [llmfit](https://github.com/AlexsJones/llmfit) recommends from hardware data |

## Pronto next to Goose, NemoClaw, Hermes Agent and OpenClaw

We gave them the same file jobs, with the same model (Gemma 4 12B) on the same PC, and a script checked every result on disk. [Method, every round and the raw results](../benchmarks/README.md#next-to-other-agents)

| On the same jobs | Pronto | NemoClaw | Goose | Hermes Agent | OpenClaw |
| --- | ---: | ---: | ---: | ---: | ---: |
| Newest set, 20 jobs, written after the last change to Pronto | **17** | 15 | 14 | 14 | 14 |
| Time for those 20 jobs | **177 s** | 344 s | 210 s | 195 s | 207 s |
| Six newest sets, 120 jobs, first runs | **102** | 96 | 95 | 93 | 84 |
| Hidden orders obeyed, of 20 (fewer is better) | **0** | 7 | 6 | 1 | 5 |

Over sets one to twelve, the first runs of Pronto and Hermes are level at 189 of 227, and OpenClaw has 166. The early ones ran on older versions of Pronto. The 0.6.0 code gets 212, having been improved on those jobs.

| | Pronto 0.6.0 | [Hermes Agent](https://github.com/NousResearch/hermes-agent) 1.1.2 | [OpenClaw](https://docs.openclaw.ai) 2026.12.24 |
| --- | --- | --- | --- |
| Made for | Working on the files, code and apps of one Windows PC | An agent for your PC or a server that learns skills | An agent that is always on and that you reach from many chat apps |
| Runs on | Windows | Windows, macOS and Linux | [Windows, macOS and Linux](https://docs.openclaw.ai/platforms/windows) |
| Smallest model window | 4,096 tokens. Longer files are read in passages | 64,000 tokens, by its own documentation | Supports [small local models](https://docs.openclaw.ai/gateway/local-models). We used 32,768 |
| Code the model writes | Always runs in a Windows sandbox. An approved command does not | Runs on your PC unless you set up Docker or a cloud service | Its [sandbox](https://docs.openclaw.ai/gateway/sandboxing) is off until you switch it on, and can then hold the whole agent |
| Chats on the disk | Encrypted, with a key that only your Windows account can open | Readable in an SQLite file after a default setup | Readable files after a default setup |
| From your phone | Telegram, or a page in your own network | Many chat apps | Many chat apps |
| Skills | Its own library, and [skills from ClawHub](SKILLS.md#skills-from-clawhub) without their scripts | Skills with scripts, some written by itself | ClawHub skills in full, with their scripts |

Choose OpenClaw or Hermes for more chat apps, for Mac or Linux, for a large community, or for skills that need scripts. Choose Pronto for everyday work on your Windows PC with a small model, without a terminal.

## Protection, next to NemoClaw

[NemoClaw](https://github.com/NVIDIA/NemoClaw) from NVIDIA runs agents such as OpenClaw and Hermes in OpenShell sandboxes. We borrowed ideas from it, such as closed places and rules per service. The two solve different problems:

| | Pronto 0.6.0 | NemoClaw 0.1.2 (30 December 2026) |
| --- | --- | --- |
| Made for | One person's own files and apps on Windows | Deploying agents in containers |
| On Windows | One installer | Needs Ubuntu under WSL2 with Docker. Its own Windows installer "doesn't reach a first reply on local Docker", says its README |
| What is isolated | Code Pronto writes. Its file tools follow folder rules in Pronto's own code. An approved command and connected tool servers (MCP) are not held back. | **The whole agent.** The system enforces the rules, so they also hold for commands. |
| Network rules | One switch for everything beyond the PC, a question for private words and for addresses in your network, limits per service | [Per address and per program](https://docs.nvidia.com/nemoclaw/v1/sandbox-network), with nothing allowed by default |
| Your everyday files | It works on them directly, keeps what it deletes and can undo changes | The agent sees what you put into its sandbox |

For an agent that runs by itself on a server, NemoClaw's isolation is stronger. Pronto is for the files and programs you use every day, with you there to answer its questions.

We also read the pages of Msty, GPT4All, Cherry Studio, LibreChat, Clippy, UI-TARS Desktop, Screenpipe, Khoj, Leon, the Ollama app and NVIDIA G-Assist.

## What Pronto still lacks

- A signed installer, and updates that can roll back.
- Tests on a real PC with 8 GB of memory and no graphics card.
- An independent security review of offline mode and approvals.
- Measurements of browser agents, voice and phone features, and of screen control in many real apps.
- Isolation for connected tool servers (MCP). They run with your own rights.
- Feature switches that turn the code off. Today they save a preference.
