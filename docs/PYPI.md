# OpenPronto

A private AI assistant for Windows that runs on your own PC, with local models through [Ollama](https://ollama.com). It works with your files, writes and tests small programs, and asks before it changes something.

![Pronto's window](https://raw.githubusercontent.com/pranavsaigandikota/OpenPronto/main/docs/openpronto-chat.png)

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
