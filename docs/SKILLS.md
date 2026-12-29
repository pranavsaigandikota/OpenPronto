# Skills: teach Pronto a kind of task

A skill is a short guide that tells Pronto how to do one kind of task, such as writing meeting notes your way or reviewing a contract with your checklist. You can add skills since v0.4.1.

A skill is a folder with a file called `SKILL.md`. This is an open format, so a skill written for another assistant often works in Pronto too. The folder can hold other files, such as templates or examples, that the guide points to.

A skill adds instructions, not abilities. If it needs a tool Pronto doesn't have, Pronto uses the closest one it has, and that may not be enough.

## The skill library

Open **Skills** in the sidebar. The library has free skills that people wrote and shared. Choose one, read its text and what it needs, and press **Add skill**. You can also look at them [on the website](https://pranavsaig.dev/OpenPronto/skills/), or use a terminal:

```
openpronto skills search letter
openpronto skills show plain-letter
openpronto skills add plain-letter
```

- **Needs.** Each skill of the library says what it uses, for example "read files". While it is in use, Pronto refuses everything else, even if the skill or the model asks for it. One request uses one skill.
- **Updates.** Pronto never updates a skill by itself. The card says "Update ready". You see which lines change and whether it needs more than before, and decide.
- **Internet.** Pronto gets the list when you open the page, and a skill when you open its details. Never in the background, and not in offline mode. Skills you have keep working offline.
- **Films.** `make-a-film` makes films with [FilmasticAI](https://github.com/pranavsaigandikota/FilmasticAI), a separate program for this PC. It needs an NVIDIA graphics card and about 130 GB. Pronto shows you the plan and the time before it starts, and is slow while a film is made.

## Skills from ClawHub

[ClawHub](https://clawhub.ai) is a public website with skills that anyone can publish, mostly for an assistant called OpenClaw. Search it under **Skills → Online**, or in a terminal:

```
openpronto skills search --online meeting notes
openpronto skills show steipete/weather
openpronto skills add steipete/weather --allow web
```

Strangers write these skills, and nobody at Pronto reads them first. So they get tighter limits than the skills of the library:

- **You see everything before you add one:** who wrote it, its downloads, its licence, the full text, what is left out, and sentences that deserve a second look.
- **You choose what it may do.** Without a tick it can only write in the chat. You can allow it to read files, change files, use the web, or run code in the sandbox. It can never get your mail, other services you connected, or commands. Think twice before you allow both the web and your files.
- **Only text is kept.** Scripts, programs and pictures are left out and named, and so are files more than one folder deep. A skill that needs them may not work fully.
- **Some can't be added:** those ClawHub's checks call suspicious or malicious or have not finished, and those with hidden characters or orders to get round you. Pronto's check is strict, so it also stops some harmless ones.
- **Many need OpenClaw.** Pronto tells you when a skill wants programs, commands or keys that it doesn't give to a skill. Such a skill may still help as a guide, or not at all.
- **Internet.** Pronto asks clawhub.ai only when you search or open a skill. It sends the words you search for and the name of the skill, and like every website ClawHub sees your internet address. Nothing is sent in offline mode. Skills that the author keeps on another website can't be added.

To update a skill or change what it may do, open its **Details** under **Your skills** and press **Look for a new version, or change what it may do**.

## Add a skill from a file

Press **Add from a file** on the Skills page, or drop the file there:

- **A `.md` file:** one skill in one file.
- **A folder:** a skill's folder, or one with several skills in it.
- **A `.zip` or `.skill` file:** Pronto unpacks it.

Under **Your skills**, the row **Skills already on this PC** appears when Pronto finds skills of other assistants in your user folder. It looks in folders such as `.agents\skills`. The button adds all of them.

Pronto copies the files, so the originals stay as they are. If you change the original later, add it again to replace Pronto's copy. A skill can have up to 400 files and 20 MB. Files over 2 MB and folders called `backup` are left out.

Pronto tells you what it left out and why. A skill that doesn't say what it needs can use all of Pronto's tools, with the usual questions.

## How Pronto uses skills

You can **name one**. Then Pronto always reads it for that request:

- "Use the meeting-notes skill on this: …"
- "/meeting-notes …"

Say the word "skill" or type the slash. "Use grilling on the steaks" is an ordinary sentence, so a name alone isn't enough.

Or just **ask**. Pronto compares your request with each skill's description, by meaning and on your PC. If one or two are close, the model is told about them and can open one. If none is close, the model doesn't hear about your skills.

The comparison uses the small `nomic-embed-text` model that setup installs. Without it, skills work only by name. Requests of one or two words are not compared. Small models sometimes don't open a skill that fits, so name it when it matters.

The [Coder](CODER.md) uses skills in the same way. It can read the skill's other files, but not change them.

## Switch off or remove

Each skill you added has a switch and a **Remove** button under **Skills → Your skills**. The bar there shows how much of the model's memory for a chat the longest one takes, and warns when it is a lot for your PC. Switched off, a skill stays in the list, but Pronto's chat and the Coder don't open it, even when you name it. **Remove** deletes Pronto's copy at once. The original is not touched.

## Write your own

The short way is below. [Make a skill](MAKE_A_SKILL.md) has the full template and shows how to share one.

1. Make a folder, for example `meeting-notes`.
2. In it, make a text file called `SKILL.md` with this text:

```markdown
---
name: meeting-notes
description: Turn rough meeting notes into a short summary with decisions and to-dos. Use when the user pastes notes from a meeting or a call.
---

# Meeting notes

1. Read all of the notes before you write.
2. Write three parts, in this order:
   - **Summary:** two or three sentences.
   - **Decisions:** one line each.
   - **To do:** one line each, as "Name: task, by date".
3. If a task has no name or date, write "not said". Never guess one.
4. Keep names, numbers and dates exactly as they are in the notes.

Example of a to-do line: "Ana: send the price list, by Friday".
```

3. Press **Add from a file** and choose the folder `meeting-notes`.
4. Try it: "Use the meeting-notes skill: we met Ana and Tom, going with the blue design, Ana sends prices Friday."

Tips:

- **The description decides when Pronto offers the skill.** Say what it does and when to use it, in words you would type.
- **Keep the guide short.** Small models follow ten clear lines better than three pages. Put long reference material in a second file and say in the guide when to read it.
- **Show one example** of a good result.
- To have a skill used only when you name it, add the line `disable-model-invocation: true` under the description.

## Safety

**Only add skills you trust.** A skill is a set of instructions for an assistant that can work on your PC. Read its `SKILL.md` first; it is plain text.

- **Pronto scans a skill when you add it.** It refuses one with known bad signs, such as "ignore previous instructions", hidden PowerShell commands, a download piped straight into a shell, or a command that wipes a drive. It checks `SKILL.md` again each time it loads the skill.
- **Skills of the library are checked more strictly**, by the same rules on the website and in the app: text files only, no program code, no hidden characters, no known tricks in several languages. A person reads each one before it is published. Each file is compared with a checksum when you add it.
- **A skill never reaches Pronto's own files**, such as settings, chats and other skills.
- **The scanner is simple.** It looks for a few fixed patterns in text and common script files. A harmful skill in other words gets through, and a harmless one can be refused, for example a security guide that quotes such a command. "Added" doesn't mean "safe".
- **Adding a skill runs nothing.** Scripts in its folder are only copied.
- **The usual approval still applies.** Steps that ask you first still ask when a skill suggested them. Read the question as carefully as ever, and choose **Deny** if you don't recognise the step.
