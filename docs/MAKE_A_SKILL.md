# Make a skill

A skill is a text file that tells Pronto how to do one kind of task. If you can explain the task to a colleague in a note, you can write one. No programming.

You can keep it for yourself or share it in the [skill library](https://pranavsaig.dev/OpenPronto/skills/).

## A template to copy

Make a folder named after the skill, for example `packing-list`. In it, make a text file called `SKILL.md`:

```markdown
---
name: packing-list
version: 1.0.0
description: Writes a packing list for a trip from the place, the dates and the plans. Use when the user packs for a trip.
category: Everyday
author: Your name or nickname
licence: MIT
needs: none
examples:
  - "Use the packing-list skill: four days in Oslo in March, one business dinner"
---

# Packing list

1. You need the place, the dates and what is planned. Ask for what is missing.
2. Write the list in four parts: Papers, Clothes, Bathroom, Other.
3. Give a number for clothes, such as "4 shirts".

Rules:

- At most 30 things.
- If you don't know the weather there, say so. Don't guess.
```

| Line | What to write |
| --- | --- |
| `name` | The name of the folder: small letters, digits and hyphens, at most 40 |
| `version` | `1.0.0` at first. Raise it with every change. |
| `description` | What it does, then "Use when...". 20 to 300 characters. The first sentence is on the card. Pronto compares the whole line with requests. |
| `category` | `Everyday`, `Work`, `Study`, `Developers` or `Creative` |
| `needs` | What it uses, see below. `none` when the chat is enough. |
| `hides` | Optional. `private details` makes Pronto replace mail addresses, sign-in secrets, IP addresses and user names in paths by [removed], in what the skill reads and answers. It can't recognise everything, such as names of people. |
| `examples` | One to five requests a person would type. Put quotes around one with a colon in it. |

## What it needs

Users see this before they add the skill. While it is in use, Pronto refuses every tool that is not covered.

| Need | What it opens |
| --- | --- |
| `read files` | Looking into files and folders |
| `change files` | Creating, changing, moving and deleting files, with Pronto's usual question |
| `web` | Searching the web and reading pages |
| `mail and services` | Services the user connected, such as Gmail |
| `run code in the sandbox` | Code that can't reach files or the internet |
| `FilmasticAI` | Making films with FilmasticAI |

Ask for as little as you can. Several needs are separated by commas. PowerShell, the mouse and other programs are never available.

## What makes a good one

- **One task.** "Turn notes into a to-do list" works. "Help with office work" doesn't.
- **Short.** Under 700 words. Small models follow ten clear lines better than three pages.
- **Steps in order, then rules.** Say what the result should look like, and show one example.
- **Say what to do when something is missing.** "Write 'not said'" stops a model from making things up.
- **Try it with a small model**, three times, with real material. Is each step followed?

## Try it

Open **Skills** in Pronto, press **Add from a file** and choose your file or folder. You see what Pronto thinks of it before you add it. Then ask: "Use the packing-list skill: ..."

## Rules for shared skills

- Only `.md`, `.txt`, `.csv` and `.json` files. At most 10 files and 200 KB. `SKILL.md` has at most 12,000 characters.
- No programs, scripts, program code, pictures or web page code. For a placeholder write `[name]`, not angle brackets.
- Links only with `https://`, only to ordinary pages, and only with the need `web`.
- No orders to skip a question, to hide something from the user, to change Pronto's settings, or to touch other skills.
- Your own words, or text whose licence allows it.

## Share it

1. Fork [the project](https://github.com/pranavsaigandikota/OpenPronto) and put your folder into `library/`.
2. Run `python scripts/build_library.py`. It checks the skill and updates the list and the website page.
3. Open a pull request. Copy this into it:

```markdown
- [ ] The skill does one task, and I tried it with this model: ...
- [ ] It needs as little as possible
- [ ] I wrote the text, or its licence allows sharing it under the licence I named
- [ ] There is nothing private in it
- [ ] `python scripts/build_library.py --check` passes
- [ ] For a change: the version is higher
```

A program then checks the format, the limits and known bad patterns. **It can't catch everything**, because a harmful order can be put in countless ways. So a person reads every skill, and every change to one, before it is published.

After that it is in the library for everyone. People who already have it see "Update ready", read what changed and decide themselves.
