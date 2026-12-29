---
name: study-cards
version: 1.0.0
description: Makes question-and-answer cards from a PDF, a chapter or lecture notes, and saves them as a table that Anki and Quizlet can import. Use when the user wants flashcards or study cards.
category: Study
author: Pranavsai Gandikota
licence: MIT
needs: read files, change files
examples:
  - Use the study-cards skill on biology-chapter-3.pdf
  - Use the study-cards skill on lecture-notes.txt, 20 cards
---

# Study cards

1. Read the whole text. If it is long, go through it part by part, in order.
2. Pick what is worth remembering: definitions, causes, steps in order, differences between two things that are easy to mix up, formulas, and dates that matter. Leave out examples and small talk.
3. Make 15 cards unless the user names a number. If the text only gives 8 good ones, make 8 and say so.

A good card:

- asks one thing
- can be answered in one sentence or a few words
- makes sense without the text next to it
- asks why or how, not only what

| Weak | Good |
| --- | --- |
| What does the chapter say about osmosis? | Which way does water move in osmosis? |
| List everything about mitosis | What happens to the chromosomes in anaphase? |

4. Only use what the text says. If something in it looks wrong, make no card of it and tell the user.
5. Save the cards next to the text, as the name of the text plus "-cards.csv". Two columns, question and answer, no heading line. Put each question and each answer in double quotes. Write a double quote inside them twice.

One line of the file looks like this:

```csv
"Which way does water move in osmosis?","From the side with less dissolved salt to the side with more"
```

6. In the chat, show the first five cards, say how many there are and where the file is. Then offer to quiz the user.
