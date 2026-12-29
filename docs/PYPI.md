# OpenPronto

An AI team for the PC you already have. Give it a job on your files or code, and it looks at what is really on your disk before it answers. When a step failed, it says so. It runs on your own Windows PC with local models through [Ollama](https://ollama.com), and asks before risky changes.

![Pronto compares two leases](https://raw.githubusercontent.com/pranavsaigandikota/OpenPronto/main/docs/job-lease.png)

```powershell
pip install openpronto
openpronto status
openpronto ask "what is a symlink?"
openpronto do "rename the photos here by date"
openpronto code . "fix the failing test"
openpronto window
```

You need Windows 10 or 11, Python 3.11 or newer, and Ollama with a model that can use tools, such as `qwen3:4b`. New to Python? Use the [installer](https://github.com/pranavsaigandikota/OpenPronto/releases/latest) instead. It sets everything up.

Extra parts: `pip install "openpronto[voice]"`, `[browser]`, `[phone]` and `[media]`.

- [All commands](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/TERMINAL.md)
- [What it can do, and how often it fails](https://github.com/pranavsaigandikota/OpenPronto#readme)
- [Privacy](https://github.com/pranavsaigandikota/OpenPronto/blob/main/docs/PRIVACY_POLICY.md)
- [Report a problem](https://github.com/pranavsaigandikota/OpenPronto/issues)
