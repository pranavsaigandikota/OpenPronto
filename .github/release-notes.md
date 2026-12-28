Buddy is a free assistant that runs on your own Windows PC. This version is much better at jobs on your files.

**Better at real jobs**
- Ten everyday jobs, such as sorting a messy Downloads folder, run three times each with Qwen3-VL 8B: 28 of 30 runs now pass. Version 0.3.0 passed 14.
- Buddy looks at the result on disk before it says "done". If something failed, the answer says **Not done** and names it. If it ran out of steps, it says **Not finished**.
- Jobs also work in a long chat, not only in a new one.
- Exact sums, disk space and folder sizes. Buddy won't add up numbers from your files that it hasn't read.
- PDF and Word files can be read in every install.

**New**
- Choose where AI models are installed: **Tools & MCP → Where models are installed → Change…** shows each drive and its free space. Buddy can copy the models you have and never deletes the old ones.

**Safer**
- Buddy asks before it types or presses keys in another window, unless you asked it to type.
- Approval windows say in plain words what will happen.

**Install:** download and run `BuddySetup.exe`. You need Windows 10 or 11, internet for setup and about 8 GB of memory. To update, run it over the old version. Your chats and settings stay.

**Good to know**
- Turning a mix of text and PDF receipts into a spreadsheet still goes wrong about half the time. Check the result.
- The installer is not signed yet, so Windows may warn about an unknown publisher.
- It was tested on one Windows 11 PC and on GitHub's clean Windows machine, not yet on a low-end PC. Changing the models folder was tested with one small model.
- Small models make mistakes. Read each approval before you accept it.
