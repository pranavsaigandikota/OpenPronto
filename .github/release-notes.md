Buddy is a free assistant that runs on your own Windows PC. This version checks quick commands such as "close Spotify" before it says they worked, and lets you correct what it remembers.

**New in v0.3.5**
- **Closing apps:** "close Spotify" closes it and checks. If the app is still open, for example because it asks whether to save, Buddy says so. Before, it could press a shortcut and claim the app was closed.
- **Folders and searches:** "open my downloads folder", "search Google for ramen" and "play lofi on YouTube" now open the right thing straight away.
- **"Remember that...":** Buddy saves it first and then says so. If saving fails, it tells you.
- **Changing your mind:** "I prefer light mode" now replaces "I prefer dark mode". Before, Buddy took the two for the same thing and kept the old one.
- Buddy no longer says it is opening an app that isn't installed, or "Done." when nothing happened.

**From v0.3.4: a real conversation**
- Buddy answers first, keeps it short, has opinions, and stops. No more "Would you like me to...?" at the end of every reply.
- It keeps the whole recent chat in view, not just your last three messages. When a chat gets long, the oldest part becomes short notes, and what you said about yourself stays in your own words.
- It remembers earlier chats. Ask "what did we talk about last time?" or simply carry on. Closing Buddy no longer makes it forget the open chat.
- If you ask about something you never told it, it says so more reliably instead of making something up.
- The notes stay on your PC, unless you turn on a cloud model. Turn this off with **Settings → Remember past chats**, or delete them with **Forget past chats**.

**Fixes from v0.3.4**
- **PCs with a small graphics card or none:** with a model bigger than about 1B, every chat message could fail with "the prompt is longer than the context length". Chat and PC commands work there now.
- **Mail:** with a full inbox, Buddy could lose your question and answer "It seems you've shared a list of emails". Fixed.
- **Mail:** "Is there anything from a real person?" now looks through your inbox. Before, Buddy searched for addresses it had made up.
- "How do I free up disk space?" gets an answer. Buddy no longer opens programs when you only ask how.

**Install:** download and run `BuddySetup.exe`. You need Windows 10 or 11, internet for setup and about 8 GB of memory. To update, run it over the old version. Your chats and settings stay.

**Good to know**
- In our test of 14 everyday PC commands with Qwen3-VL 8B, all 14 worked, also at the smallest memory setting. Unusual wording can still confuse a small model.
- On one PC the setup window crashed near the end of an update, while setup itself finished. If you see that, click OK and start Buddy from the Start menu.
- In our tests with Qwen3-VL 8B, Buddy answered all 5 questions about facts from early in a long chat, in each of four runs. The old version answered none of 5. The chats were invented and short, so expect misses in real life. Smaller models forget and make things up more often.
- Signing in to Gmail and reading mail has worked with one real account. Notion, Linear and Vercel are still untested with real accounts. If one fails for you, please [open an issue](https://github.com/pranavsaigandikota/BuddyAI/issues).
- Turning a mix of text and PDF receipts into a spreadsheet can still go wrong.
- The installer is not signed yet, so Windows may warn about an unknown publisher. Norton may run it in a sandbox first: [what to do](https://github.com/pranavsaigandikota/BuddyAI#troubleshooting).
- Not tested on a real low-end PC yet. We only limited the memory on a fast one. Read each approval before you accept it.
