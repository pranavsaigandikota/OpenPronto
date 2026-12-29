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
| The model misunderstands you and damages files | Changes, commands and unknown programs wait for your click, and the question shows the real path or command. Many file changes can be undone. | `pc_tools.py`, `safety_gate.py` | Commands and connected services can't be undone. The Coder changes files in its project folder without asking each time. |
| A page or file tells the model to act | Text from outside is marked as such for the model, whatever its language, and doesn't count as your approval. Steps that change or send something ask you in any case. | `safety_gate.py`, `pc_tools.py` | Pronto's own chat and the Coder don't mark each text. The model can still be misled in its answer, or propose a bad step. Read each approval. |
| Text from your files or mail leaves in a web search or an address | Once a chat holds text from files, the library, Git, commands, mail, your screen or a service, a search with words you didn't write asks first and shows the exact words. So does an address that neither you nor a search named, and a link from a web page. A yes to file changes doesn't cover this. | `pc_tools.py`, `workspace_ui.py` | About 200 everyday words such as "best" or "price" never ask. The agents' browser doesn't check each step. Links in an answer can carry text to a site if you click them. |
| A web page makes Pronto open your router or a program on this PC | Addresses on this PC or in your network ask every time, however they are spelled, unless you typed that address. Names are looked up and each redirect is checked before Pronto follows it, five at most. Pronto connects to the address it checked. | `net_policy.py`, `pc_tools.py` | Behind a proxy, the proxy looks names up itself. Your browser and the web agents' browser follow links and redirects on their own. |
| A cloud model gets private text | Cloud models are off until you add a key. **Keep private things on this PC** then keeps chats with text from files, mail, library, notes or services on the local model. Every request to a cloud model is listed in Activity. | `cloud_brain.py`, `activity.py` | What you type or paste yourself goes to the cloud model, and so does the path of your home folder. If no local model is installed, such a chat gets an error instead of an answer. |
| The model changes or deletes a lot in a connected service, for example after a long chat has pushed your "ask me first" out of its memory | You choose per service: read only, ask before changes, or off, and can switch single tools off. This is checked when a tool is called. Sending, deleting, archiving and bulk changes ask every time and show how many items there are. | `mcp_client.py`, `workspace_ui.py` | Pronto recognises these steps by the tool's name and arguments, so an odd name can hide one. It still asks once, but "Approve all" can then cover it. Text you type can't switch a service to read only; the setting does. |
| The model says a step in a connected service worked, but it failed | Pronto reads the server's error flag and common error answers, and lists the failed step under **Not done** | `mcp_client.py`, `pc_tools.py` | A server that reports success for something it didn't do is believed. |
| The model makes up a source | Pronto adds a list of the pages and files it really opened | `pc_tools.py` | It shows what was opened, not that the answer agrees with it. Made-up sources in the text above it stay there. An answer from search results alone has no list. |
| Code written by the model does harm | It runs in a Windows AppContainer: no network, no access to your files, limits on time and memory. No isolation, no run. | `sandbox.py` | A command you approve in the Coder runs outside the sandbox, with your rights and internet access. See [the Coder guide](CODER.md#what-runs-in-the-sandbox-and-what-asks-first). |
| Data leaves the PC | Offline mode refuses connections beyond the PC and the hosts you trust | `net_policy.py` | It doesn't control Ollama or other programs. [Details](OFFLINE_AND_ADMIN.md#what-this-does-not-cover) |
| Someone on the network sends Pronto requests | Pronto opens no port to other devices unless you switch that off. The phone page then needs a token for each device. | `net_policy.py`, `phone_chat.py` | |
| Saved passwords leak | Encrypted with your Windows account, never given to a model, filled in only on the site they were saved for | `vault.py` | Programs running under your account could decrypt them |
| A command or local MCP server reads keys from Pronto's environment | Environment variables that look like a key, token or password are left out, unless you name them in `PRONTO_PASS_ENV` | `net_policy.py` | It goes by names and known shapes. The program can still read your files and your Windows account settings. |
| A sign-in token leaks | Encrypted with your Windows account and sent only to the server it was issued for | `mcp_oauth.py` | Same as above |
| A skill contains bad instructions | Scanned when added and before use. Its text is marked as somebody else's, and an address in it counts as named by nobody. Tools outside its stated needs are refused in code, and so are Pronto's own files and other skills. The limits of a service and every question still apply. | `skills.py`, `skill_library.py` | The scan finds known patterns. A skill can still give bad advice, or suggest a bad step within its needs. One that states no needs, as those made for other assistants, can use all tools. Only add skills you trust. |
| The skill library, or the way to it, is tampered with | One fixed https address and no redirects. Each file must match the size and checksum in the list, pass the same check as on the website, and state the needs the list shows. Text files only. Nothing updates without your yes. | `skill_library.py`, `scripts/build_library.py` | The list isn't signed. Somebody who controls the project on GitHub could publish a skill that passes the check. |
| A film starts by surprise and blocks the PC for hours | Starting one asks every time, with the plan and the expected time, also after "Approve all". Only what the question showed is filmed. | `skill_library.py`, `workspace_ui.py` | Writing the plan uses the graphics card for some minutes without a question. FilmasticAI itself has no password, so other programs on this PC can use it too. |
| An MCP server is malicious | Tools that change something ask first. Only reading tools of services from Pronto's own list run without asking. | `pc_tools.py`, `mcp_client.py` | A local MCP server is a program with your user rights. Only add servers you trust. |
| A tampered download of Pronto | Each release lists SHA-256 checksums | `.github/workflows` | The installer is not signed yet |

## Locked down mode

One of the setup modes, called `regulated` in settings files. It turns offline mode on, refuses cloud models, and blocks export, import and the developer API. It can't be left from inside the app. Automatic model choice prefers administrator-approved models.

It does not keep files in a separate workspace, sign off results or write a tamper-evident log. An experimental library in `regulated_pipeline.py` has functions for those, but the app doesn't use it.

A mode doesn't make an organisation compliant with a law or standard. That also depends on its rules, its people and the rest of its systems.

## Advice from a model

Answers can be wrong or incomplete. They are not medical, legal or financial advice. A person who is qualified to decide should check anything that matters. Pronto comes without warranty: see the [licence](../LICENSE).
