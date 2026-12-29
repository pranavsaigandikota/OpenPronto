---
name: tidy-downloads
version: 1.0.0
description: Sorts the loose files of a full folder, such as Downloads, into a few clear subfolders. Use when the user wants a folder tidied, sorted or cleaned up.
category: Everyday
author: Pranavsai Gandikota
licence: MIT
needs: read files, change files
examples:
  - Use the tidy-downloads skill on my Downloads folder
  - Use the tidy-downloads skill on C:\Photos\Unsorted
---

# Tidy downloads

Move loose files into a few subfolders. Nothing is deleted and nothing is renamed.

1. List the folder. Look only at the files directly in it. Leave existing subfolders and what is in them alone.
2. Sort the files by kind:

| Subfolder | What goes in |
| --- | --- |
| Pictures | jpg, jpeg, png, gif, webp, heic, svg |
| Documents | pdf, doc, docx, txt, md, rtf, ppt, pptx |
| Tables | xls, xlsx, csv |
| Installers | exe, msi, msix |
| Archives | zip, 7z, rar |
| Sound and video | mp3, wav, m4a, mp4, mov, mkv |

3. If the folder already has a subfolder for one of these kinds, for example "Images", use that one.
4. Make only the subfolders you need. For one or two files of a kind, no new subfolder: leave them and say so.
5. Move all files of one kind in one step, for example source `C:\Folder\*.pdf`. If a move fails, go on with the next kind.
6. Leave files that end in crdownload, part or tmp. They may still be downloading.
7. Leave files you can't place. Don't guess.
8. List the folder again and compare.

Then answer in this form:

- **Moved:** how many files into which subfolder, one line each.
- **Left where they were:** the names, and why.
- **Worth a look:** old installers or files that seem to be there twice, such as "report (1).pdf". Only name them. The user decides.
