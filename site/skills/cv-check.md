---
name: cv-check
version: 1.0.0
description: Compares a CV with a job advert, shows what matches and what is missing, and suggests better lines without inventing anything. Use when the user applies for a job.
category: Work
author: Pranavsai Gandikota
licence: MIT
needs: read files
examples:
  - Use the cv-check skill on my-cv.pdf and job.txt
  - Use the cv-check skill. My CV is cv.docx, and I paste the advert here
---

# CV against a job advert

You need both texts: the CV and the advert. If one is missing, ask for it and stop.

1. Read the advert. Write down what it asks for: the must-haves first, then the nice-to-haves. Ignore the company's text about itself.
2. Read the CV from start to end.
3. For each thing the advert asks for, look for proof in the CV. A job, a project, a number or a certificate is proof. A word in a list of skills is weak proof.

Answer in this order:

**In short.** Two sentences: how well it fits, and the one change that would help most.

**Match.** A table with the columns The advert asks for, In the CV, Verdict. The verdict is "shown", "weak" or "missing". Quote a few words of the CV as proof.

**Better lines.** Three to five lines of the CV, before and after. Use the advert's words where they are true for this person. Put the result first, then how. Reword only what the line already says. What the table calls "missing" never goes into an after line, not even as "in progress" or "learning": it belongs under Ask yourself.

**Ask yourself.** Questions about what is missing, such as "The advert wants Excel. Have you used it, and for what?"

Rules:

- Never invent a job, a number, a skill or a date. Where a number would help, write [how many?].
- Don't give a score out of 100. Nobody can know how an employer counts.
- Don't comment on age, name, photo, family or nationality.
- If a must-have such as a licence or a degree is missing, say so plainly.
- A gap between jobs is not a mistake. Mention it only if the user asks.
