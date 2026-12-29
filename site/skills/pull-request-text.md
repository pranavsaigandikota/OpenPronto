---
name: pull-request-text
version: 1.0.0
description: Writes the title and description of a pull request from the changes in a git project, with what to test and what to look at closely. Use before opening or updating a pull request.
category: Developers
author: Pranavsai Gandikota
licence: MIT
needs: read files
examples:
  - Use the pull-request-text skill on C:\code\shop
  - Use the pull-request-text skill for the changes in this project
---

# Pull request description

1. Look at the changes with the tool git_changes and the project's folder. Reading the files alone doesn't show what changed. If there are none, say so and stop.
2. Open the changed files where the change alone doesn't explain itself.
3. Find the reason for the change. If the commits or the user don't give one, ask. Don't make one up.
4. Write:

```text
[Title: a verb, what changes, at most 70 characters]

Why
[the problem, in one to three sentences]

What
- [one line for each change a reviewer has to understand]

How to test
1. [a step and what should be seen]

Look closely at
- [a risky place, with file name]
```

Rules:

- Describe what the code does now. Leave out how you got there.
- One line for each idea, not for each file. Group renames and formatting into one line.
- Name anything that breaks: a changed setting, a new dependency, a database change, a removed option.
- Don't say that tests pass unless you saw them pass. Write "not run" instead.
- If the changes do two unrelated things, say so and suggest how to split them.
- No praise and no filler such as "various improvements".
- If you see something in the changes that should not be published, such as a sign-in secret or a customer's name, put that first.
