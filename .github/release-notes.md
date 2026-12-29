Buddy is a free assistant that runs on your own Windows PC. This version talks like a person, remembers what you told it, and works on PCs with less graphics memory.

**A real conversation**
- Buddy answers first, keeps it short, has opinions, and stops. No more "Would you like me to...?" at the end of every reply.
- It keeps the whole recent chat in view, not just your last three messages. When a chat gets long, the oldest part becomes short notes, and what you said about yourself stays in your own words.
- It remembers earlier chats. Ask "what did we talk about last time?" or simply carry on. Closing Buddy no longer makes it forget the open chat.
- If you ask about something you never told it, it says so more reliably instead of making something up.
- The notes stay on your PC, unless you turn on a cloud model. Turn this off with **Settings → Remember past chats**, or delete them with **Forget past chats**.

**Fixes**
- **PCs with a small graphics card or none:** with a model bigger than about 1B, every chat message could fail with "the prompt is longer than the context length". Chat and PC commands work there now.
- **Mail:** with a full inbox, Buddy could lose your question and answer "It seems you've shared a list of emails". Fixed.
- **Mail:** "Is there anything from a real person?" now looks through your inbox. Before, Buddy searched for addresses it had made up.
- "How do I free up disk space?" gets an answer. Buddy no longer opens programs when you only ask how.

**Install:** download and run `BuddySetup.exe`. You need Windows 10 or 11, internet for setup and about 8 GB of memory. To update, run it over the old version. Your chats and settings stay.

**Good to know**
- In our tests with Qwen3-VL 8B, Buddy answered all 5 questions about facts from early in a long chat, in each of four runs. The old version answered none of 5. The chats were invented and short, so expect misses in real life. Smaller models forget and make things up more often.
- Signing in to Gmail and reading mail has worked with one real account. Notion, Linear and Vercel are still untested with real accounts. If one fails for you, please [open an issue](https://github.com/pranavsaigandikota/BuddyAI/issues).
- Turning a mix of text and PDF receipts into a spreadsheet can still go wrong.
- The installer is not signed yet, so Windows may warn about an unknown publisher. Norton may run it in a sandbox first: [what to do](https://github.com/pranavsaigandikota/BuddyAI#troubleshooting).
- Not tested on a real low-end PC yet. We only limited the memory on a fast one. Read each approval before you accept it.
