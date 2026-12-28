# BuddyAI

BuddyAI is a Windows desktop copilot that combines local speech and vision models with workstation automation. It accepts voice, text, screen, webcam, and phone inputs. It streams spoken replies, carries context across turns, coordinates browser agents, and runs local media jobs.

## Technical feature inventory

| Area | Implementation |
| --- | --- |
| Desktop runtime | PyQt6 tray and HUD, global hotkeys, persisted settings, system status events, and an asyncio orchestration loop. |
| Audio I/O | PortAudio via sounddevice, Silero VAD, configurable phrase or openWakeWord detection, faster-whisper/CTranslate2 on CUDA, speaker embeddings, echo screening, F5-TTS and Windows SAPI fallback. |
| Multimodal context | Active-window screenshots, screen change detection, window metadata, webcam presence and gestures, phone attachments, and prompt context assembled per turn. |
| Local models and memory | Ollama streaming chat, vision and function schemas, short dialogue history, SQLite facts and episodes, embedding retrieval, and a background memory learner. |
| Browser and desktop tools | Playwright/CDP and Win32 UI Automation, background browser profiles with lock recovery, desktop cursor overlays, guarded tools, site research, and user-taught workflows. |
| Agent orchestration | Parallel browser tasks, dependency-based handoffs, shared findings, writers and reviewers, per-job cancellation, and model and browser concurrency limits. |
| Media production | Local prompt-to-video, source reference and motion workflows, ComfyUI graph submission and checkpoints, OpenJutsu segment processing, narration, music, captions, FFmpeg assembly, and a Blender automation lane. |
| Remote access and integrations | FastAPI/WebSockets with token authentication, Tailscale phone chat, file and image sharing, Wake-on-LAN utilities, Govee light feedback, and optional local Noise Studio integration. |

The core inference stack is local. Browser research and optional integrations use network services. The README records workstation-specific measurements for the core speech pipeline. Those figures describe development runs on one RTX 4070 Ti SUPER, not a production latency SLA.
