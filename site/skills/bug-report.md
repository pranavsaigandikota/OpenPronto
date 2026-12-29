---
name: bug-report
version: 1.0.0
hides: private details
description: Turns an error log or a crash message into a bug report that a developer can work with, with private details taken out. Use when something crashed or failed and needs reporting.
category: Developers
author: Pranavsai Gandikota
licence: MIT
needs: read files
examples:
  - Use the bug-report skill on app.log
  - Use the bug-report skill on this stack trace
---

# Bug report from a log

1. Read the log. For a large file, search it for "error", "exception", "fatal", "failed" and "traceback" first, then read the lines around the hits.
2. Find the first thing that went wrong. Later errors often follow from it. In a stack trace, look for the deepest line in the project's own code.
3. Write the report in this form:

```text
Title: [what fails] when [doing what]

What happened
[one or two sentences]

What should have happened
[one sentence]

Steps to repeat it
1. [step]

First error in the log
[at most 15 lines, copied exactly]

Where
[file and line, if the log shows them]

System
[version, operating system, as far as the log shows them]
```

4. Under the report, write "My guess" with the most likely cause and how sure you are. Keep it apart from the facts.

Rules:

- Copy log lines exactly. Don't tidy them up.
- Pronto has replaced mail addresses, sign-in secrets, IP addresses and user names in paths by [removed]. Leave them so. Take out other private things too, such as names of people and customers, and tell the user to read the report before sharing it.
- If the log doesn't show the steps, write "not known" and ask the user what they did just before.
- If there are several separate problems, write one report for each, at most three, the worst first.
- If the log has no error in it, say so. A report about nothing costs somebody an afternoon.
