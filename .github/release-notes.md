Buddy is a free assistant that runs on your own Windows PC. This version plans a job before it starts, checks the result against your request, and can connect to Gmail.

**Plans first, checks after**
- For a file job with several steps, Buddy makes a plan, does the work, then compares the folder with what you asked. If something is missing it tries again, twice at most, then stops and tells you what is not done.
- If you press Deny, it doesn't try again.
- Prefer speed? Switch it off under **Tools & MCP → Plan first and check the result**.

**Connects to your services**
- **Gmail, Notion, Linear and Vercel:** under **Tools & MCP**, press **Connect** and sign in on their own page. Buddy asks before it changes anything.
- **In Gmail** it can search and read mail and write drafts. It can't send: you press Send. Google makes you register your own copy first, which takes a few minutes. [Step by step](https://github.com/pranavsaigandikota/BuddyAI#connect-gmail)
- You can also add any other MCP server by its address or command.

**Smaller fixes**
- After it edits a list, Buddy reads the real number of lines instead of guessing.
- Approval windows show empty values, and put long text last so the important part comes first.

**Install:** download and run `BuddySetup.exe`. You need Windows 10 or 11, internet for setup and about 8 GB of memory. To update, run it over the old version. Your chats and settings stay.

**Good to know**
- A passed check is not a guarantee. On six kinds of job kept back for testing, Qwen3-VL 8B passed 25 of 30 runs. In 4 of 26 runs where every check passed, the result was still wrong. The checks repaired nothing there and add a few seconds per job. On a weaker model they mostly help Buddy admit that a job isn't complete. [All numbers](https://github.com/pranavsaigandikota/BuddyAI/blob/main/benchmarks/README.md#plan-check-do-verify)
- Signing in was tested with a stand-in service, and mail jobs with an invented mailbox, not yet with a real Gmail, Notion, Linear or Vercel account. If it fails for you, please [open an issue](https://github.com/pranavsaigandikota/BuddyAI/issues).
- Turning a mix of text and PDF receipts into a spreadsheet can still go wrong.
- The installer is not signed yet, so Windows may warn about an unknown publisher.
- Not tested on a low-end PC yet. Read each approval before you accept it.
