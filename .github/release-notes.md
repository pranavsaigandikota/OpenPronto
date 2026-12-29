Buddy is a free assistant that runs on your own Windows PC. This version lets it run code safely, search your documents, remember logins, react to new files, and show you every step it took.

**New in v0.4.1**
- **The Coder:** choose a project folder and say what to build or fix. It plans, edits, runs your tests and tries to fix what fails. Say **undo** to take back the last job. [Guide](https://github.com/pranavsaigandikota/BuddyAI/blob/main/docs/CODER.md)
- **Skills:** add `SKILL.md` guides from a folder, a zip or the ones already on your PC under **Tools & MCP → Skills**. Only add skills you trust. [Guide](https://github.com/pranavsaigandikota/BuddyAI/blob/main/docs/SKILLS.md)
- **Runs code in a sandbox:** Buddy can write a small Python, JavaScript or PowerShell program and run it without internet and without access to your files, apart from copies of the ones it needs. Time and memory are limited. If the sandbox can't start, nothing runs.
- **Your library:** add folders under **Tools & MCP → Your library** and ask “what do my notes say about the lease?” It searches by word and by meaning, on your PC.
- **Routines that wait for a file:** “when a PDF is added to my Downloads”, “when C:\logs\app.log changes”.
- **Saved logins:** “remember my GitHub login” opens a form. Passwords are encrypted with your Windows account and never reach the model, the chat or an export. With the browser module, Buddy can sign in for you on that site only, and asks first.
- **Activity page:** your requests with their steps, tool calls and speed, the model memory in use, and the exact lines that Buddy's file tools changed. Changes made by a PowerShell command show as a tool call only.
- **Learns from failed steps:** when a job hit a problem and found a way around it, Buddy remembers that for similar jobs.
- **Git:** ask “what did I change since my last commit?”
- **Faster file edits:** with Ollama 0.40 or newer, Buddy guesses ahead from text already in the file. Giving back an edited file went from about 105 to 1,250 tokens per second on an RTX 4070 Ti SUPER. Normal chat stays the same speed. It takes effect after you restart Ollama or your PC. If your Ollama can't load a model with it, Buddy turns it off. To keep it off yourself, remove the Windows environment variable `LLAMA_ARG_SPEC_TYPE` and set `BUDDY_SPECULATION` to `0`.

**Changed**
- **New look:** a pure black window, one font everywhere, plain icons, and buttons that fade. If you liked the green, it is under **Settings → App colors**.
- **Screen description is off:** Buddy no longer describes your screen in the background. To have it back, switch on **Settings → Describe my screen in the background**. It still looks when you ask. Window titles and this description are never sent along to a cloud model.
- **Regulated mode is now called Locked down.** It works as before, and its description now says only what it does.
- **Requests from this PC only:** nothing on your network or the internet can send Buddy a request. **The phone page is therefore off now.** To use it, turn off **Settings → Requests from this PC only** and restart Buddy.

**Fixed**
- With Windows in light mode, some titles and windows were dark text on a dark background.
- Commands with a space in a path: Buddy tells the model where quotes are missing, so it can correct the command.
- Misplaced commas in a calculated number, such as 4,543,965,37, are put right.

**Install:** download and run `BuddySetup.exe`. You need Windows 10 or 11, internet for setup and about 8 GB of memory. To update, run it over the old version. Your chats and settings stay.

**Good to know**
- **The Coder needs a good model.** Of our small test jobs, Gemma 4 12B finished 36 of 36 and Qwen3-VL 8B only 6 of 24. [What we measured](https://github.com/pranavsaigandikota/BuddyAI/blob/main/docs/CODER.md#what-we-measured)
- We tested the other new features with Qwen3-VL 8B on one PC. Smaller models will use them less reliably.
- Signing in with a saved login was tested on made-up pages, not on real sites. Sites with a CAPTCHA or a second step still need you.
- Turning a mix of text and PDF receipts into a spreadsheet can still go wrong. Check the rows.
- Signing in to Gmail and reading mail has worked with one real account. Notion, Linear and Vercel are still untested with real accounts. If one fails for you, please [open an issue](https://github.com/pranavsaigandikota/BuddyAI/issues).
- The installer is not signed yet, so Windows may warn about an unknown publisher. Norton may run it in a sandbox first: [what to do](https://github.com/pranavsaigandikota/BuddyAI/blob/main/docs/TROUBLESHOOTING.md).
- Not tested on a real low-end PC yet. We only limited the memory on a fast one. Read each approval before you accept it.
