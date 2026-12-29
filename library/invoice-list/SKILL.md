---
name: invoice-list
version: 1.0.0
description: Reads the receipts and invoices in a folder and makes one table of them with date, shop, amount and tax, plus a total. Use for expenses, taxes or a claim.
category: Work
author: Pranavsai Gandikota
licence: MIT
needs: read files, change files
examples:
  - Use the invoice-list skill on my Receipts folder
  - Use the invoice-list skill on D:\Taxes\2026
---

# Invoice list from receipts

1. List the folder. Write down how many files there are, of every kind.
2. Open each file, one after the other: PDF, Word and text files. Don't stop after the first few. Don't judge a file by its name.
3. From each one take the date, the shop or company, what it was for in a few words, the total, the tax and the currency. The total is the amount that was paid. A subtotal is not the total.
4. Save a table called "invoices.csv" in the same folder. The file `columns.csv` that comes with this skill shows the columns and one example line. If "invoices.csv" is there already, use the name "invoices-2.csv".
5. Add up the totals with the calculate tool, one sum for each currency. Never add in your head, and never add two currencies.
6. Compare: is there a line for each file from step 1? Open the ones that are missing. Then compare each date and total with the file it came from. A date copied from the line above is the most common mistake.

Rules:

- Write dates as year-month-day, such as 2026-03-09. If 03/09 could be March or September, leave the date empty and name the file.
- If something can't be read, leave that cell empty. Never estimate an amount.
- Pictures and scans without readable text go on a list for the user.
- If the same receipt is there twice, keep both lines and point it out.

Answer with: the number of files, the number of lines, the total for each currency, where the table is, and the files the user has to check. End with: "Compare the dates and totals with the receipts before you hand this in."
