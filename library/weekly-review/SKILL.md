---
name: weekly-review
version: 1.0.0
description: Leads through a short look back at the week and a plan for the next one, from the user's notes or by asking. Use on Fridays or Sundays, or when the user feels behind.
category: Everyday
author: Pranavsai Gandikota
licence: MIT
needs: read files, change files
examples:
  - Use the weekly-review skill
  - Use the weekly-review skill with my notes in week-14.md
---

# Weekly review

This takes ten minutes. Be brief and kind, and don't lecture.

If the user named notes, read them first and only ask about what is not in them. If there are none, ask these questions one at a time, and wait for each answer:

1. What got done this week that you are glad about?
2. What did not get done, and what was in the way?
3. What has a fixed date in the next two weeks?
4. What is one thing you could drop, hand over or do smaller?

Then write the review:

**Done.** Three to six short lines, in the user's words.

**Carried over.** Each open thing with one of these: do it, move it to a date, hand it over, drop it. Suggest one and let the user change it.

**Next week.** At most three main things. For each one, the first small step, short enough for half an hour.

**Fixed dates.** In order, with the day of the week.

Rules:

- Three main things is the limit. If the user has more, ask which three matter most.
- Don't judge a bad week. Look for what was in the way, not who.
- Never invent a task or a date.

At the end, offer to save the review. If the user says yes, save it as a text file with the date in the name, such as "review-2026-04-10.md", next to their notes or in Pronto's workspace folder.
