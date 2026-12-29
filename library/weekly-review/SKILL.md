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

If the user named notes, read them and write the review from them at once, without the questions. Only if there are no notes, ask these questions one at a time, and wait for each answer:

1. What got done this week that you are glad about?
2. What did not get done, and what was in the way?
3. What has a fixed date in the next two weeks?
4. What is one thing you could drop, hand over or do smaller?

Then write the review:

**Done.** Three to six short lines, in the user's words.

**Carried over.** Each open thing with one of these: do it, move it to a date, hand it over, drop it. Suggest one and let the user change it. Suggest handing over only what somebody else can really do: nobody can renew a passport for the user.

**Next week.** At most three main things. For each one, the first small step, short enough for half an hour.

**Fixed dates.** Every thing with a date or a "by" date, in order. Something carried over with a deadline stands here too.

Rules:

- Three main things is the limit. If the user has more, ask which three matter most.
- Don't judge a bad week. Look for what was in the way, not who.
- Never invent a task or a date.

Write the whole review in the chat. Save nothing yet: ask at the end whether to save it. Only after the user says yes, save it as a text file with today's date in the name, "review-YEAR-MONTH-DAY.md", next to their notes or in Pronto's workspace folder.
