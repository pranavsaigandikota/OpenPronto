An AI team for the PC you already have. Buddy AI is now **OpenPronto**, and the assistant is called Pronto. To update, run the installer over the old version: your chats, settings and models stay.

**New in v0.5.0**
- **Faster.** Without a graphics card, the first words come after about 3 seconds instead of 20, with the same model. [How we measured](https://github.com/pranavsaigandikota/OpenPronto/blob/main/benchmarks/README.md#speed)
- **More often right.** 29 of 30 everyday jobs, up from 14 in v0.3.0, also with the same model. Pronto says "Not done" when a step failed.
- **Message it from your phone** through Telegram, free, with no port opened on your PC. [How to link](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/PHONE_CHAT.md)
- **Long chats and long files.** Ask about something from hundreds of messages ago, or about page 50 of a contract, on an ordinary graphics card.
- **46 ready-made connections**, from Gmail and Google Calendar to Todoist, Jira and Home Assistant.
- **A skill library**, plus skills from ClawHub and any `.md` skill file. Pronto picks a fitting one by itself. You see what each one may do before you add it.
- **Your files are better protected.** Pronto works in folders you allow and asks elsewhere. Passwords, keys and Windows itself stay closed, even after a yes.
- **A terminal version:** `openpronto ask`, `do` and `code`.

[Everything that changed](https://github.com/pranavsaigandikota/OpenPronto/blob/main/CHANGELOG.md)

**Install:** download and run `OpenProntoSetup.exe`. You need Windows 10 or 11, internet for setup, about 8 GB of memory and about 8 GB of free disk space.

**Good to know**
- The installer is not signed yet, so Windows may warn about an unknown publisher. Norton may run it in a sandbox first: [what to do](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/TROUBLESHOOTING.md).
- The phone link is tested against a stand-in for Telegram, not yet over the real service. Most of the 46 connections are new and [not tried with a real account](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/CONNECTIONS.md#what-we-really-tried).
- The Coder needs a good model, such as Gemma 4 12B. An 8B model solved only 6 of our 24 small test jobs.
- Not tested on a real low-end PC yet. Read each approval before you accept it.
