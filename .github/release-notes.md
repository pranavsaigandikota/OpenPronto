Pronto is a free assistant that runs on your own Windows PC. This version makes the first start more reliable and keeps the Coder's fixes small.

**New in v0.4.2**
- **Smaller fixes from the Coder.** When you ask for a fix, it no longer adds input checks you didn't ask for. It may still add a test for the bug. [What we measured](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/CODER.md#what-we-measured)
- **No more false alarms:** on a new install, "Meeting heads-up" reported a failure every 30 minutes on weekdays. It and "Morning brief" now start paused, because they need the browser module and a Google sign-in. If you already have Pronto and don't use them, pause them under **Routines**.
- **Optional modules:** tick them under **Settings → Module preferences** and run OpenProntoSetup.exe again. Before, setup ignored your choice.
- **Web agents use Edge** when Brave is not installed.

**Fixed**
- Setup that was closed halfway can be repeated. It also works when winget is broken.
- An interrupted model download no longer counts as finished, and Pronto checks the free disk space first.
- PCs with 8 GB of memory are offered a better model than the smallest one.
- Clear messages when Ollama is not running, no model is installed or another app has taken a keyboard shortcut.
- New files go to the Documents folder that Windows shows, also with OneDrive.

**Install:** download and run `OpenProntoSetup.exe`. You need Windows 10 or 11, internet for setup, about 8 GB of memory and about 8 GB of free disk space. To update, run it over the old version. Your chats and settings stay.

**Good to know**
- **The Coder needs a good model.** Use Gemma 4 12B if it fits your PC. An 8B model solved only 6 of our 24 small test jobs.
- The installer is not signed yet, so Windows may warn about an unknown publisher. Norton may run it in a sandbox first: [what to do](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/TROUBLESHOOTING.md).
- Not tested on a real low-end PC yet. Read each approval before you accept it.
- Turning a mix of text and PDF receipts into a spreadsheet can still go wrong. Check the rows.
