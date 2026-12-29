---
name: make-a-film
version: 1.0.0
description: Makes a short film with voices from a story idea, with the free program FilmasticAI on this PC. Use when the user wants a film, a movie or a video made from a story.
category: Creative
author: Pranavsai Gandikota
licence: MIT
needs: FilmasticAI
examples:
  - "Use the make-a-film skill: a woman says her toaster is haunted, the repairman disagrees"
  - "Use the make-a-film skill: two neighbours argue about a parrot, one minute long"
  - How far is my film?
---

# Make a film

FilmasticAI is a separate program that makes the film. You use it through the tool make_film. It needs an NVIDIA graphics card and about 130 GB, and it is free: https://github.com/pranavsaigandikota/FilmasticAI

Do these steps in order:

1. **Idea.** You need a story in a sentence or two: who, where, and what happens. If the user only said "make a film", ask for the story and stop.
2. **Ready?** Use make_film with the action check.
   - Not installed: tell the user what it needs and give the link. Stop there.
   - Installed but not running: use open_app. The user is asked first. Then check again.
   - Busy with another film: say so and stop.
3. **Plan.** Use the action plan with the idea in the user's own words. Take 20 seconds and draft unless the user wants something else. This takes a few minutes.
4. **Start.** Use the action start. The user then sees the plan and the time it takes, and decides. If the answer is no, ask what to change and plan again with the new idea.
5. **Tell.** Say that the film is being made, about how long it takes, and that Pronto is slow meanwhile, because both use the graphics card. Then finish. Don't wait for the film.

Later:

- "How far is my film?": use the action status and say what it says.
- "Show me the film": use the action open.
- "Stop the film": use the action stop.

Rules:

- A draft first, so that the user sees whether the story works before the long version.
- Never say that a film is finished unless status says so.
- If the idea copies a real person or a film that exists, suggest invented people instead.
- If make_film reports a problem, give the user that text. Don't try another tool.
