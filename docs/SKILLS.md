# Skills: teach Pronto a kind of task

A skill is a short guide that tells Pronto how to do one kind of task, such as writing meeting notes your way or reviewing a contract with your checklist. You can add skills since v0.4.1.

A skill is a folder with a file called `SKILL.md`. This is an open format, so a skill written for another assistant often works in Pronto too. The folder can hold other files, such as templates or examples, that the guide points to.

A skill adds instructions, not abilities. If it needs a tool Pronto doesn't have, Pronto uses the closest one it has, and that may not be enough.

## Add a skill

Open **Tools & MCP → Skills**:

- **Add folder:** choose a skill's folder, or a folder with several skills in it.
- **Add zip:** choose a `.zip` or `.skill` file. Pronto unpacks it.
- **Skills already on this PC:** this row appears when Pronto finds skills of other assistants in your user folder. It looks in folders such as `.agents\skills`. The button adds all of them.

In the zip box you can also pick a single `SKILL.md`. Then only that file is added.

Pronto copies the files, so the originals stay as they are. If you change the original later, add it again to replace Pronto's copy. A skill can have up to 400 files and 20 MB. Files over 2 MB and folders called `backup` are left out.

Afterwards Pronto lists what it added, and what it left out and why.

## How Pronto uses skills

You can **name one**. Then Pronto always reads it for that request:

- "Use the meeting-notes skill on this: …"
- "/meeting-notes …"

Say the word "skill" or type the slash. "Use grilling on the steaks" is an ordinary sentence, so a name alone isn't enough.

Or just **ask**. Pronto compares your request with each skill's description, by meaning and on your PC. If one or two are close, the model is told about them and can open one. If none is close, the model doesn't hear about your skills.

The comparison uses the small `nomic-embed-text` model that setup installs. Without it, skills work only by name. Requests of one or two words are not compared. Small models sometimes don't open a skill that fits, so name it when it matters.

The [Coder](CODER.md) uses skills in the same way. It can read the skill's other files, but not change them.

## Switch off or remove

Each skill you added has a switch and a **Remove** button under **Tools & MCP → Skills**. Switched off, a skill stays in the list, but Pronto's chat and the Coder don't open it, even when you name it. **Remove** deletes Pronto's copy at once. The original is not touched.

## Write your own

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

3. Press **Add folder** and choose `meeting-notes`.
4. Try it: "Use the meeting-notes skill: we met Ana and Tom, going with the blue design, Ana sends prices Friday."

Tips:

- **The description decides when Pronto offers the skill.** Say what it does and when to use it, in words you would type.
- **Keep the guide short.** Small models follow ten clear lines better than three pages. Put long reference material in a second file and say in the guide when to read it.
- **Show one example** of a good result.
- To have a skill used only when you name it, add the line `disable-model-invocation: true` under the description.

## Safety

**Only add skills you trust.** A skill is a set of instructions for an assistant that can work on your PC. Read its `SKILL.md` first; it is plain text.

- **Pronto scans a skill when you add it.** It refuses one with known bad signs, such as "ignore previous instructions", hidden PowerShell commands, a download piped straight into a shell, or a command that wipes a drive. It checks `SKILL.md` again each time it loads the skill.
- **The scanner is simple.** It looks for a few fixed patterns in text and common script files. A harmful skill in other words gets through, and a harmless one can be refused, for example a security guide that quotes such a command. "Added" doesn't mean "safe".
- **Adding a skill runs nothing.** Scripts in its folder are only copied.
- **The usual approval still applies.** Steps that ask you first still ask when a skill suggested them. Read the question as carefully as ever, and choose **Deny** if you don't recognise the step.
