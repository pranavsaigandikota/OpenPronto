# Changelog

The main changes in each version. The [release pages](https://github.com/pranavsaigandikota/OpenPronto/releases) have the details, the known problems and the downloads.

## 0.6.1

- **Test this PC does everything.** It offers to download the model it needs, shows the progress, and writes one report with the results, how fast the model reads and writes, what Ollama has loaded and free disk space. A test that fails leaves a report too. No files, chats or names of yours go into it.
- **One window on first start.** It suggests a model for the PC, and one press installs that one model. The bigger thinking and coding models are a tick box.
- **The test keeps to itself.** It works only in its own temporary folder, also when your Documents folder is on OneDrive, refuses commands that describe your PC or network, and stops when you close Pronto.
- **Safer setup.** A downloaded Ollama setup runs only if Ollama signed it.

## 0.6.0

**New**
- **Screen control reads the controls.** Pronto asks Windows for the real names and places of buttons, fields, menus and lists instead of guessing them from a picture. It fills in a form in one go, sees what each step changed, sets sliders by number, and still uses the picture for things that are only painted.
- **Processor only.** Settings → Performance keeps every request off the graphics card, for PCs without one or while you play. It says what the model really runs on, refuses a model that doesn't fit in free memory and names one that does. In a terminal: `openpronto models compute cpu`.
- **Rewind or fork at any message.** Point at a message and two buttons appear. *Rewind to here* takes the chat back, puts your message in the box so you can change it, and can undo the files that were changed since. *Fork from here* opens a new chat with everything up to that point and leaves the first one alone.
- **Carry on after a crash.** If Pronto or the PC stops in the middle of a job with files or code, Pronto offers to carry on at the next start. It knows which steps are done and which one had begun. In a terminal: `openpronto resume`.
- **Lessons and skills that don't help are dropped.** After four tries where fewer than half of the jobs got finished, Pronto stops using a lesson from past jobs, or picking a skill by itself. You can still name the skill.
- **Choose add-ons during setup.** Voice, study, coding, browser, phone and media can be ticked or left out.
- **Pronto says why something takes long,** such as loading a big model for the first time, in the window and in the terminal.
- **Test this PC.** A button under Settings runs ten everyday jobs on made-up files and saves a report to the Desktop, with the PC's parts, the results and whether a newer version is out.
- **Receipts are checked.** After making a spreadsheet of receipts or invoices, Pronto reads it back against the files. A row that is missing, extra or wrong, a total that doesn't add up, or a receipt it can't read is reported as Not verified.
- **Autopilot (risky).** Off unless you turn it on. Pronto then changes and deletes files and runs commands without asking. It still asks before sending anything, using connected services or the desktop, installing, and before deleting or running a command after it read the web. Mistakes may not be undoable.
- **Add-ons.** Add, update or remove voice, study, browser, phone and media after setup, in Settings or with `openpronto addons`.
- **Updates.** The setup version now downloads a newer release, checks it against the release's checksum and installs it when you quit. Turn it off or choose "Tell me" under Settings.
- **Skill offers.** When a skill in the library fits your request, Pronto offers to add it.
- A delete question lists everything inside the folder, under Details.
- **OBS Studio** joins the ready-made connections. Not tried with OBS yet.
- **One Pronto everywhere.** The app, its icon and the website now show the same character: a tan face with mint ears. If you gave yours another colour, it keeps it.

**Safer by default**
- **Your data is encrypted on the disk.** Chats, memory, activity, past jobs, the library, routines and study decks, with AES-256 and a key only your Windows account can open. Files you have are encrypted the first time this version opens them. An older version can't read them afterwards.
- **Locked down mode needs encryption.** If it is missing, Pronto doesn't open instead of saving readable files.
- **A security log that shows tampering.** Every step and refusal is signed together with the one before. See it with `openpronto security` or in Settings.
- **Pages can't plant memories.** What Pronto learns by itself after a chat now has to rest on words you wrote. Files that assistants read as standing orders, such as `AGENTS.md`, ask before a change unless you named them.
- **The developer key is encrypted** like the other keys. Starting the developer API shows it.
- **File jobs take less time.** Pronto no longer plans before a file job unless you switch that on: the look at the disk did better alone. An answer that passes that look is not written a second time. Pronto reads a small folder in one go, thinks only after something failed, and skips a second opinion that could change nothing.
- **Pronto tries the Python it writes** in the sandbox before it calls a file job done.
- **Files can't give orders.** If a text Pronto read says to change a file you never mentioned, Pronto asks you first, also after "Approve all" and on Autopilot. Without anybody there, it doesn't do it. Our own test had found one such trick that worked.
- Pronto asks before it saves a memory note, and before it adds or changes a routine.
- It asks before typing into an editor such as VS Code, whose terminal could run the text.
- Undo copies older than 30 days are deleted.

**Fixed**
- **Screen control misses less.** It looks at a painted target in an enlarged close-up, which stops clicks landing above it. It clicks menus and dropdown entries, no longer takes a menu for the window's close button, finds the name or key a model wrote in the wrong place, and no longer presses = twice in Calculator.
- **The receipt check raised false alarms.** A receipt saved twice may now be listed once, and making an invoice from hours is no longer checked as receipts.
- After checking a job on disk, a model's note to itself could replace the answer. The answer is now kept.
- Removing the Study add-on would have taken PDF and Word reading with it.
- Asked to reword a message, Pronto could drop or move its deadline ("today" became "when you have a moment").
- **Checking a finished job took too long.** With models that think, such as Gemma 4, the plan and the final check could each take up to half a minute.
- **Code for file jobs.** Pronto now offers the model its sandbox for every job with files. Code runs there on copies and needs no approval. Before, small models did sums, ages and lists in their heads.
- **Results of that code reach your folder.** What the code saved or moved is put in place by Pronto itself, subfolders included, with the same questions, checks and undo as any other change. Before, a file could stay behind in the sandbox while the job was called done.
- **Pronto compares a result with your request.** It tells the model when a table's first line is not the one you asked for, when rows have another number of columns, when lines don't have the form you gave, or when text you didn't ask to remove is gone.
- Pronto stops when a model writes the same text again and again, instead of using up its steps.
- **Replacing a word changes whole words only.** Renaming `calc` no longer turns `recalc` into something else, and changing number 4 leaves 40 alone.
- Pronto no longer leaves a script in your folder that you didn't ask for.
- A garbled tool call from the model no longer ends the job. Pronto asks the model for it again.
- When an answer names a step that is still to do, such as "I need to update the file", Pronto has it done before it answers.
- A step you did not approve is now reported as not done, whatever the model says.
- **Models that don't fit your graphics card read faster.** Pronto measures such a model once on your PC, a little after an answer, and keeps a larger batch only if it reads clearly faster. On our 16 GB card, a 53 GB model with 80 billion parameters and an 18 GB one read prompts about 3 times as fast and a 23 GB one 2.3 times, with writing about as fast as before. Models that fit are left alone. `openpronto models tune` does it on demand.

## 0.5.0

**Changed**
- The app is now called OpenPronto. It was called BuddyAI. The assistant in it is Pronto, and the wake phrase is "Hey Pronto". To keep saying "Hey Buddy", set it as your wake phrase in the voice settings.
- The blue character is now the app icon and logo.
- Answers start sooner. In our test, the first words came after 2.9 s instead of 20.3 s without a graphics card, and after 0.45 s instead of 0.60 s with one ([details](benchmarks/README.md#speed)).
- The whole interface is calmer and more even: four text sizes, one accent colour, short fades that follow Windows' animation setting (or **Settings → Appearance & replies**), long answers that stay in view while they are written, and windows down to 880×560.
- Questions and messages have their own look: a rounded card with the agent's creature over a dimmed window, buttons that say what they do, and Enter never deletes anything.
- No more status dots. The creature spins while Pronto works, also at the bottom of the sidebar.
- The code is now a Python package, `openpronto`, instead of 75 files in the top folder. `main.py` still starts the app. The installer removes the old files when you update.
- An update keeps the old install folder, so chats, settings, sign-ins and models stay where they are. `BUDDY.md` files and `BUDDY_...` settings still work.
- Pronto's file tools now work only in its workspace and in folders you allowed. Name a folder in your request and it may look there. Other places ask, once or always for that folder. Your Coder project, library folders and the folders your routines watch are taken over; library and routine folders for looking only.
- Windows, installed programs, other accounts, browser profiles, keys and Pronto's own data stay closed to the file tools, even if you say yes.
- Deleted files and folders go to the undo store or the Recycle Bin. If neither can keep them, the question says so.
- Deleting or moving a folder, or more than 20 files, shows how many files and how big they are.
- "Approve all" covers only more file changes in the same folder. Deleting, commands and connected tools ask every time. In the Coder it covers one exact command.
- PowerShell commands that delete files, erase disks, remove backups, switch off protection or hide what they run are refused. Other commands say in plain words what they do. An approved command still runs with your rights ([what is not covered](docs/THREAT_MODEL_AND_CONTROLS.md#your-files)).
- Routines work only in allowed folders and never delete.
- Settings has a new page, "What Pronto may do".

**New**
- **Long chats and long files.** The model gets the newest messages word for word, notes about the rest, and the earlier passages that fit your question, found in your own words. Attach a long file and Pronto reads the parts that matter, or all of it part by part for a summary or a list. We tried a 60,000-token contract and a 38,000-token chat, also with a 4,096-token window.
- A very long skill is no longer cut off. The model gets its contents and the parts that fit the job.
- Tables in Word files are read too.
- You can add any `.md` file as a skill, and Pronto picks one that fits the job by itself.
- **Message Pronto from your phone** through Telegram, free. One phone is linked with a code that works once, and no port is opened on your PC. Commands and mail still wait for you at the PC ([how](docs/PHONE_CHAT.md)). It is tested against a stand-in for Telegram, not yet over the real service.
- **46 ready-made connections**, up from a handful, with a search box under Tools & MCP. We tried only a few of them with a real account ([which ones](docs/CONNECTIONS.md#what-we-really-tried)).
- **Skills from ClawHub.** Search them under **Skills → Online**. Pronto shows each one, asks for its limits and leaves its scripts out.
- Start a message with "idea:" and Pronto looks into it: who has done it, what speaks against it and a first step.
- Ask for the weather in a town. The forecast comes from Open-Meteo.
- **Skill library.** Open **Skills** to find small guides for tasks such as sorting a folder, study cards or a plain-language letter. You read each one and see what it needs before you add it. While a skill is in use, Pronto refuses everything it didn't ask for ([guide](docs/SKILLS.md)).
- You can add a skill from a single `.md` file, write your own and share it ([how](docs/MAKE_A_SKILL.md)). `openpronto skills` has `search`, `show`, `add`, `remove`, `on` and `off`.
- The skill `make-a-film` makes films with FilmasticAI, if you have it on this PC.
- `openpronto ask`, `do`, `code` and `chat` work in a terminal without the window, with the same questions before a change ([all commands](docs/TERMINAL.md)).
- Pronto can look facts up on Wikipedia before it answers. This is off until you switch it on, because the main words of your question are sent there.
- **Keep private things on this PC**, on by default: if you use a cloud model, chats with text from your files, mail, library, notes or services are answered by the model on your PC, and the chat says so.
- Activity lists every request to a cloud model: when, to whom, how many characters and what kind of content, never the text.
- For each connected service you can choose "Read only", "Ask before changes" or "Off", and switch single tools off, under Tools & MCP. Pronto's code enforces it, not the model.
- Sending, deleting, archiving and bulk changes in a service ask every time, and the question says how many items are affected. "Approve all" doesn't cover them.
- Answers from web pages, your files or your library end with a short list of what Pronto really opened. It comes from the steps, not from the model.
- A skill can promise to hide private details. Pronto then replaces mail addresses, sign-in secrets, IP addresses and user names in paths before the model sees them. `bug-report` does this.
- Pronto and your own agents play along when you joke, and stop when something is really wrong.

**Fixed**
- Attached text files were cut after 20,000 characters without saying so.
- Chats kept only the last 300 messages.
- A new agent used the first model in the list, often the tiny starter model. It now uses the model of your main chat until you choose another one.
- An answer could say that a file was saved when no file was. Pronto now sends the model back to do it, and says "Not done" if it still didn't.
- After "delete the .tmp and .log files" Pronto looks which ones are left, deletes them too, or names them under "Not done".
- File search skipped folders named `build`, `dist` and `target` everywhere. Now it does so only inside code projects.
- Small models tried to read PDFs with PowerShell and then left them out. They are now sent to the tool that can read them.
- In a terminal, "my Receipts folder" now means the one in the folder you are in.
- Small models answered jokes and small talk with "I can't assist with that request". Pronto now asks them again for a real answer.
- Asked to add a line to a short file, a small model could replace the whole file with it. Pronto now refuses that.
- Words inside an attached text counted as if you had typed them, so a question about a text could start a file job.
- With a small context, Pronto forgot everything but the last message of the chat.
- When Pronto had started Ollama on a PC without a graphics card, each message loaded the chat model again.
- Pronto didn't know today's date, so plans and "next Friday" could be wrong.
- The Coder could not add a test for a new function to an existing test file, because it counted the longer import line as a change to the old tests. If tests you asked for are still missing, it now tries once more and otherwise says "Not done".
- A review of your files could leave out a dated point. Pronto now names what is missing to the model before the file is saved.
- The speed of chat answers was not recorded.
- The voice chat could write a new file in Documents, Desktop or Downloads without asking, and didn't show which open file it would change.
- Checking a Python backend left `__pycache__` folders in it.
- Everything Pronto reads on the web, in files, mail and services is now marked as outside text for the model, in every language. Before, only text with known English phrases was.
- When a step in a connected service failed, such as saving a Gmail draft, the answer could say it had worked. Such steps are now listed under **Not done**.
- Text from your files or mail could end up in a web search without a question. Once a chat holds such text, Pronto shows you the exact words first, unless they are all your own.
- A web page could make Pronto open addresses in your own network, such as your router, without asking. Such addresses now ask every time unless you typed them, also when a page redirects there.
- The question about a web address that nobody named was skipped, and the page was read without your answer.
- A drive that fills up while a file is written no longer costs you the old text. This also goes for the Coder, undo and folders deleted from another drive.
- When several agents changed one file at the same moment, all but the last change were lost. Now they take turns.
- If a file changes while Pronto asks whether to replace it, your yes no longer counts, and your newer text stays.
- A Git project from somebody else could make Pronto show files from any folder, also keys. Such a project is no longer looked at.
- An answer with a hidden picture could make the small panel connect to another computer without a question. Pronto's windows no longer load such pictures.
- The question before a step cut long lines, so the end of a command or a path was missing. It now shows the start and the end, long gaps, characters that can't be seen, look-alike letters in web addresses and the folder that files come from.
- The Coder shows what `npm test` and other `package.json` scripts really run, and refuses the ones that delete outside the project.
- More ways to write a deleting command are refused. Commands that ask another PC or cut the network connection no longer run without a question.
- Error messages could name files in folders you had not allowed.
- Asking whether a program is safe could start it. Programs and scripts named by their path now start without a question only if you say "open" or "run".
- Nothing is written into a project's `.git` folder, where it could run at your next commit.
- Pronto's own chat asks before it searches YouTube with words from your files or mail.
- The model could delete a skill you taught it by a similar name, for good. It now needs the exact name, and the skill is kept in the data folder under `skills_deleted`.
- The phone page can fetch only files in folders you allowed, and no longer copies them to Google Drive unless asked.
- Approved commands and local MCP servers no longer get the keys and tokens in Pronto's environment. To pass one on purpose, see [the Coder guide](docs/CODER.md#what-runs-in-the-sandbox-and-what-asks-first).

## 0.4.2

**Changed**
- When you ask the Coder for a fix, it no longer adds input checks you didn't ask for. It may still add a test for the bug.
- "Morning brief" and "Meeting heads-up" start paused, because they need the browser module and a Google sign-in. On a new install they reported a failure every 30 minutes.
- Web agents use Edge when Brave is not installed.

**Fixed**
- Modules you tick under **Settings → Module preferences** are installed when you run BuddySetup.exe again.
- Setup can be repeated after it was closed halfway, works when winget is broken, and no longer stops at the shortcuts when a folder name has unusual letters.
- An interrupted model download no longer counts as finished, and Buddy checks the free disk space first.
- PCs with 8 GB of memory are offered a better model than the smallest one.
- Clear messages when Ollama is not running, no model is installed, the browser module is missing or another app has taken a keyboard shortcut.
- New files go to the Documents folder that Windows shows, also with OneDrive.
- The steps to run Buddy from source install every package it needs.

## 0.4.1

0.4.0 was never released.

**Added**
- The Coder: works on a project folder, runs its tests and tries to fix what fails.
- Skills from a folder, a zip or ones already on your PC.
- A sandbox for small programs Buddy writes: no internet, no access to your files.
- Your library: search your own folders by word and by meaning.
- Routines that wait for a file, saved logins, the Activity page, lessons from failed steps, questions about Git changes.
- Faster file edits with Ollama 0.40 or newer.

**Changed**
- New look: a pure black window, one font everywhere, plain icons, and buttons that fade. Other colours are under **Settings → App colors**.
- Buddy opens no port to other devices by default, so the phone page is off until you turn off **Requests from this PC only**.
- Buddy no longer describes your screen in the background unless you switch it on. Window titles and that description are not sent to a cloud model.
- The Regulated mode is now called **Locked down**, and its description says only what it does.
- Settings by environment variable are called `BUDDY_...`. The old `JARVIS_...` names still work.

**Removed**
- Leftover code for hand gestures, and the MediaPipe package it needed. Camera pictures on request still work.

**Fixed**
- Dark text on a dark background when Windows is in light mode.
- Missing quotes around paths with a space, and misplaced commas in calculated numbers.

## 0.3.5

- "Close Spotify" and other quick commands are checked before Buddy says they worked.
- Opening folders and searching the web work straight away.
- A changed preference replaces the old one.

## 0.3.3 and 0.3.4

- Shorter answers that come first, and conversations Buddy can follow and pick up later.
- Chat works again with small context sizes on PCs with a small graphics card or none.
- Better answers about mail when the inbox is full.

## 0.3.2

- Plans a file job with several steps, then checks the result against the request.
- Connects to Gmail, Notion, Linear, Vercel and other MCP servers.

## 0.3.1

- 28 of 30 runs of ten everyday jobs pass, up from 14.
- Looks at the result on disk before it says "done".
- Reads PDF and Word files in every install, and lets you choose where models are installed.

## 0.3.0

- Commands and changes to existing files wait for your click.
- Text in web pages and files no longer counts as your permission.
- An original demo voice made with AI.

## 0.2.0 and 0.2.1

- Setup fixes for v0.1.1.
- Tests your models on real tasks, and moves a model to the processor when the graphics card is full.
- Offline mode with a script that checks it.

## 0.1.0 and 0.1.1

- First Windows releases.
