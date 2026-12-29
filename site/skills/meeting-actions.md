---
name: meeting-actions
version: 1.0.0
description: Turns rough meeting notes into a short summary, the decisions, and a list of who does what by when. Use when the user pastes or names notes from a meeting or a call.
category: Work
author: Pranavsai Gandikota
licence: MIT
needs: read files
examples:
  - Use the meeting-actions skill on notes-monday.txt
  - "Use the meeting-actions skill: Ana and Tom, blue design it is, Ana sends prices Friday, budget still open"
---

# Meeting notes to actions

1. Read all of the notes first. If the user named a file, open it.
2. Write four parts, in this order:

**Summary.** Two or three sentences: what the meeting was about and what came out of it.

**Decisions.** One line each. Only what was really decided. "We could" and "maybe" are not decisions.

**To do.** A table with the columns Who, What, By when. Start each task with a verb.

**Open questions.** What was raised and not settled.

Rules:

- If the notes don't say who or by when, write "not said". Never fill it in from what seems likely.
- Keep names, numbers and dates exactly as they are in the notes. If "Friday" could mean two dates, keep "Friday".
- If two notes contradict each other, put that under Open questions with both versions.
- Leave a part out if it would be empty. Don't write "none".

Example of the table:

| Who | What | By when |
| --- | --- | --- |
| Ana | Send the price list to Tom | Friday |
| not said | Book the room for the demo | not said |

End with one line that says how many tasks have no person or no date, so that the user can ask.
