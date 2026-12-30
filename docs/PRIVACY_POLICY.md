# OpenPronto Privacy Policy

**Effective Date:** December 29, 2026

OpenPronto is free, open-source desktop software that runs AI models on your own PC. There is no account, no telemetry and no server of ours. This page says what Pronto stores and what leaves your PC. Pronto is not certified for any privacy or security standard.

## What leaves your PC

These are the connections Pronto makes. **Offline mode** refuses them all, except to hosts you trust. It covers Pronto and the programs it starts, [not Ollama itself](OFFLINE_AND_ADMIN.md#what-this-does-not-cover).

| What | Goes to | When |
| --- | --- | --- |
| Your messages, the chat so far, matching notes and library passages, and the results of tools the model used | The cloud model provider you chose (NVIDIA, OpenRouter, Gemini or your own address) | Only after you add a key and switch a cloud model on. **Keep private things on this PC** is on by default. With it, a chat that holds text from your files, mail, library, notes or services is answered by the model on your PC instead. Requests with pictures and the background description of your screen are never sent. |
| Search words and visits to web pages | DuckDuckGo or Bing, and the pages that are read. Browser agents also use Google and the sites of the task. | When you ask for something from the web, or an agent looks up how to do its step. If the chat holds text from your files, mail, screen or services, a search with words you didn't write asks first and shows them. |
| The main words of a question about the world | Wikipedia | With every web search. For a normal question only if you switch on **Look facts up on Wikipedia**, which is off by default. Questions about you or your PC are not sent. |
| Nothing about you; the request only asks for the newest version | GitHub | When Pronto starts, if installed with the setup file. A newer version is downloaded from GitHub. Turn it off under **Settings**. |
| Nothing about you; the request only asks for the list of skills | GitHub | While you use Pronto, so it can offer a skill. Your request is compared on your PC. |
| The name of a town | Open-Meteo | When you ask about the weather there. The forecast comes from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0). |
| A site or search you asked for | That site, in your own browser | "Open YouTube", "search Google for..." |
| Search words for picture references | Google Images | At most three per video job, if the video plan uses web references |
| Requests for the list of skills, and for the skills you open | GitHub (raw.githubusercontent.com) | When you open **Skills**, look at a skill, or use `openpronto skills search`, `show` or `add`. Nothing about you or your skills is sent. |
| The words you search for, and the name of a skill you open | ClawHub (clawhub.ai) | When you search under **Skills → Online** or open a skill there, or use `openpronto skills` with `--online` or `author/skill` |
| Story ideas for a film | FilmasticAI on this PC. Nothing leaves the PC. | When you use the skill `make-a-film` |
| Setup and downloads: Python packages, Ollama and its models, voice and speech models, the agent browser, Node.js or uv | PyPI, GitHub, astral.sh, ollama.com, Hugging Face, Microsoft (winget, Playwright) | At setup, or when you add a model or a feature |
| What you ask of a connected service or MCP server | That service, such as Gmail or Notion. Servers can also be programs on your PC, which make connections of their own. | Only for servers you add |
| Messages, pictures and files you exchange by phone | Your own Tailscale network. If a Google Drive folder is on your PC, files you share can also be copied there. | Only if you switch the phone page on |
| Messages, photos and file questions between you and your Telegram bot | Telegram, whose servers can read them | Only if you link your phone |
| Colours and states for Govee lights | Your home network, where Pronto also looks for lights. Govee's servers only if you add a Govee key. | While **Govee light shows Pronto status** is on, which is the default |
| A wake-up signal for a PC | Your home network | When you use Wake-on-LAN |
| A video address you want to save | YouTube | When you ask for it |
| Everything the model reads and writes | Another PC of yours | Only if you set `PRONTO_OLLAMA_HOST` to it |
| Anything a command does | Anywhere | Commands you approve run as normal programs. Read them first. |

When you connect a service or download something, the other side sees your internet address, as with any program.

## 1. No Account & No Telemetry
- OpenPronto does **not** require registration, email, or login.
- OpenPronto does **not** collect, sell, or upload analytics, telemetry, crash reports, or usage metrics.
- All chats, memories (`data/memory.db`), routines, settings, and downloaded models stay on your own computer. On Windows, chats, memory, activity, the library and routines are encrypted with a key that only your Windows account can open. [What is and isn't encrypted](THREAT_MODEL_AND_CONTROLS.md#risks-and-controls)
- **Long chats** (`data/recall.db`): to find what was said earlier, Pronto turns passages of your chats and long files into numbers on your PC. The file holds those numbers and fingerprints of the passages, not the text, and is emptied when you clear or delete a chat.
- **Your screen.** Pronto knows which window is open and stores its title with each request in `data/memory.db`. It looks at the screen itself when you ask. **Describe my screen in the background** in Settings is off by default. If you switch it on, a model on your PC describes the screen from time to time, so that Pronto knows what you are working on. Neither the description nor the window title of the moment is sent to a cloud model. If a cloud model uses a tool that lists your windows, it sees the result only when **Keep private things on this PC** is off.
- Pronto keeps short notes of what you told it, partly in your own words, so that it can use them in later chats (`data/memory.db`), and a copy of the open chat (`data/open_chat.json`). What it read in your mail or files is left out of these notes. Under **Settings** you can switch off **Remember past chats** or press **Forget past chats**. If you turned on a cloud model and switched **Keep private things on this PC** off, notes that fit your message are sent to it along with the message.

- **Requests from this PC only** (Settings, on by default): Pronto opens no port that your network or the internet could reach. It has to be turned off before the phone page can be used. A phone linked through Telegram works with the switch on, because Pronto fetches those messages itself and answers one account only.
- **Saved logins** (`data/logins.json`): passwords you ask Pronto to remember are encrypted with your Windows account, so the file is useless on another PC or account. They are never shown to a model, written in a chat or included in an export. A web agent fills one in only on that site's own `https` address, and asks first unless you switch that off for the site. Programs running under your own Windows account could decrypt them, as with the passwords in most browsers.
- **Library** (`data/library.db`): text from the folders you add, indexed on this PC. Removing a folder removes its text. When an answer needs your library, the passages that fit go to the model you chose: a local model keeps them on your PC. A cloud model gets them only if you switched **Keep private things on this PC** off.
- **Activity** (`data/activity.db`) and **past jobs** (`data/past_jobs.db`): the steps of your last 300 requests, one line for each of the last 2,000 requests to a cloud model (time, provider, model, number of characters and kinds of content, not the text), and short lessons from steps that failed. A job that is under way is also written down in `data/cut_off.db`, so that Pronto can offer to carry on after a crash or a power cut. That entry is deleted when the job ends, or after 7 days, and a request with a password in it is never written there. **Activity → Clear** deletes all three. Activity also holds the text of your requests and Pronto's answers, and it keeps them when **Remember past chats** is off. **Forget past chats** does not clear it.
- **Watched folders** (`data/routine_files.json`): the names, sizes and dates of the files in folders that a routine watches, so that Pronto notices what came while it was closed.
- If one of these databases is damaged, Pronto starts a new one and keeps the old file beside it, ending in `.bad`. Clearing Activity or removing a library folder deletes that copy too.

## 2. Optional Cloud Features (Your Choice)
- In **Open**, **Custom**, and **Developer** modes, you may optionally connect external APIs or MCP servers (for example, OpenRouter or Google). The table above says what they get. Their own privacy policies apply to it.
- If you connect a service such as Gmail, Pronto talks to that service directly from your PC. We have no server in between and never see your mail or sign-in. What Pronto reads there goes to the model you chose: a local model keeps it on your PC. A cloud model gets it only if you switched **Keep private things on this PC** off. Sign-ins are encrypted for your Windows account and deleted when you remove the service.
- **Offline mode** (Settings, always on in Locked down mode) refuses connections beyond your PC and any host you or your administrator trust. Refused attempts are listed in `data/network_audit.jsonl` on your PC. [What it covers and what it doesn't](OFFLINE_AND_ADMIN.md).

## 3. Your Data & Portability
- You own 100% of your data.
- You can export your chats, memories, routines, settings, and custom skills at any time using **Export My Data** in Settings (creates a SHA-256 verified `.zip` archive) and import it onto another PC with no account required.
- The uninstaller removes the program and asks separately whether to delete your data and the models Pronto downloaded. It keeps both unless you say otherwise, and never touches models in a folder shared with other apps.
