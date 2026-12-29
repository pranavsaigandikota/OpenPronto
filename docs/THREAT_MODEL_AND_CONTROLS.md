# Threat model

What Pronto protects against, how, and what it doesn't cover. Pronto has not been reviewed by an independent security auditor. It is not certified for any standard, such as those for health or government data.

To report a problem, see [SECURITY.md](../SECURITY.md).

## What we assume

- You trust your Windows account and the programs that run under it.
- You trust Ollama and the models you install to be the programs they claim to be. You can't trust what a model says or does.
- Web pages, mails, files, skills and the answers of MCP servers can contain text written to mislead the model.

## Risks and controls

| Risk | Control | Code | Limits |
| --- | --- | --- | --- |
| The model misunderstands you and damages files | Pronto's file tools work only in its workspace and the folders you allowed. Other places need your click. Some places stay closed even then. Deleted files are kept. See [Your files](#your-files). | `file_guard.py`, `pc_tools.py`, `safety_gate.py` | An approved command and a connected service are not held to these folders, and can't be undone. The Coder changes files in its project folder without asking. |
| A page or file tells the model to act | Text from outside is marked as untrusted and doesn't count as your approval | `safety_gate.py` | The model can still be misled in its answer, or propose a bad step. Read each approval. |
| Code written by the model does harm | It runs in a Windows AppContainer: no network, no access to your files, limits on time and memory. No isolation, no run. | `sandbox.py` | A command you approve in the Coder runs outside the sandbox, with your rights and internet access. See [the Coder guide](CODER.md#what-runs-in-the-sandbox-and-what-asks-first). |
| Data leaves the PC | Offline mode refuses connections beyond the PC and the hosts you trust | `net_policy.py` | It doesn't control Ollama or other programs. [Details](OFFLINE_AND_ADMIN.md#what-this-does-not-cover) |
| Someone on the network sends Pronto requests | Pronto opens no port to other devices unless you switch that off. The phone page then needs a token for each device. | `net_policy.py`, `phone_chat.py` | |
| Saved passwords leak | Encrypted with your Windows account, never given to a model, filled in only on the site they were saved for | `vault.py` | Programs running under your account could decrypt them |
| A sign-in token leaks | Encrypted with your Windows account and sent only to the server it was issued for | `mcp_oauth.py` | Same as above |
| A skill contains bad instructions | Scanned when added and before use. It gets no tools of its own. | `skills.py` | The scan finds known patterns. Only add skills you trust. |
| An MCP server is malicious | Tools that change something ask first. Only reading tools of services from Pronto's own list run without asking. | `pc_tools.py`, `mcp_client.py` | A local MCP server is a program with your user rights. Only add servers you trust. |
| A tampered download of Pronto | Each release lists SHA-256 checksums | `.github/workflows` | The installer is not signed yet |

## Your files

Settings has a page, **What Pronto may do**, with the folders you allowed and the rules that apply now.

- **Without a question**, Pronto may change files in its workspace and in folders you gave it for changes, if the change can be undone. Replacing a whole file, moving a folder or more than 20 files, and deleting still ask.
- **Looking** is free in those folders, in folders you allowed for looking, and in a file or folder you name in your request.
- **Everywhere else it asks**, for this time only or always for that folder.
- **Some places stay closed even after a yes**: Windows, installed programs, other accounts, startup folders, Pronto's own program and data, browser profiles, and folders with keys or saved passwords.
- **A yes counts for the place that was shown.** Links, short names and other spellings are resolved first, and checked again when the file is written. If a link was swapped in between, nothing is written.
- **Deleting** moves files to Pronto's undo store, or to the Recycle Bin when they are too big to copy from another drive. If neither works, the question says that they are gone for good.
- **Routines** work only in allowed folders and never delete.

What this does not hold back:

- **A command you approve** runs with your own rights. Pronto refuses commands it recognises as deleting files, erasing disks, removing backups, switching off protection, hiding what they run, or downloading and running something. It reads the text of the command and can't see what a script or program does after it starts. A command written to get around the check can succeed, so read each one.
- **A local MCP server** is a program with your rights. Pronto checks the paths it hands over, and not what the server does.
- **The desktop agent** clicks in other programs. It doesn't type into terminals or delete in File Explorer. It can still change files through a program's own menus.
- **Programs that you start** can do what they always could.
- **Undo** keeps files on this PC. It is no backup.

## Locked down mode

One of the setup modes, called `regulated` in settings files. It turns offline mode on, refuses cloud models, and blocks export, import and the developer API. It can't be left from inside the app. Automatic model choice prefers administrator-approved models.

It does not keep files in a separate workspace, sign off results or write a tamper-evident log. An experimental library in `regulated_pipeline.py` has functions for those, but the app doesn't use it.

A mode doesn't make an organisation compliant with a law or standard. That also depends on its rules, its people and the rest of its systems.

## Advice from a model

Answers can be wrong or incomplete. They are not medical, legal or financial advice. A person who is qualified to decide should check anything that matters. Pronto comes without warranty: see the [licence](../LICENSE).
