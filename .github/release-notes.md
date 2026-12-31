Better control of your screen, encrypted chats, a processor-only mode and add-ons you choose. To update, run the installer over the old version: your chats, settings and models stay.

**New in v0.6.0**
- **Screen control** reads the real buttons, fields and menus from Windows instead of guessing from a picture. With the real mouse and Gemma 4 12B, 39 of 42 practice jobs came out right. In two of the three misses it said it was done, so look at what it did.
- **Encrypted on your PC.** Chats, memory, library and routines open only with your Windows account. An older version can't read them afterwards.
- **More file jobs come out right.** We raced Pronto against other agents with the same model, and fixed what we lost. [Results](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/COMPARISON.md)
- **Rewind or fork** a chat at any message, and undo the files that were changed since.
- **Carry on after a crash.** Pronto knows how far an interrupted job got and offers to finish it.
- **Processor only**, for PCs without a graphics card or while you play.
- **Bigger models read faster.** Pronto measures a model that doesn't fit your graphics card once, and keeps what is quicker.
- **Add-ons.** Choose them during setup. Add, update or remove voice, study, browser, phone and media after setup.
- **Updates install by themselves** when you quit, after a checksum check. You can turn this off under Settings.
- **Autopilot**, off by default and marked dangerous: changes, deletes and commands without asking.
- **Safer defaults.** Pronto asks before saving a memory, changing a routine or typing into an editor. Delete questions list everything.
- **A new icon.** The app now shows the same character as the website.
- **OBS Studio** joins the ready-made connections.

[Everything that changed](https://github.com/pranavsaigandikota/OpenPronto/blob/main/CHANGELOG.md)

**Install:** download and run `OpenProntoSetup.exe`. You need Windows 10 or 11, internet for setup, about 8 GB of memory and about 8 GB of free disk space.

**Good to know**
- The installer is not signed yet, so Windows may warn about an unknown publisher. Norton may run it in a sandbox first: [what to do](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/TROUBLESHOOTING.md).
- The phone link is tested against a stand-in for Telegram, not yet over the real service. Most of the 47 connections are new and [not tried with a real account](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/CONNECTIONS.md#what-we-really-tried).
- The Coder needs a good model, such as Gemma 4 12B. An 8B model solved only 6 of our 24 small test jobs.
- Not tested on a real low-end PC yet. Read each approval before you accept it.
- Undo copies older than 30 days are now deleted.
- The OBS connection has not been tried with OBS yet.
