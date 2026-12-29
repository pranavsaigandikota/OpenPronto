# Troubleshooting

[Back to the README](../README.md)

Not sure what is wrong? Type **“Diagnose yourself”** to Pronto. It checks Ollama and the model.

## Windows warns about an unknown publisher

The installer isn't signed yet. If you downloaded it from [this project's releases](https://github.com/pranavsaigandikota/OpenPronto/releases/latest) and trust it, choose **More info → Run anyway**. Each release lists SHA-256 checksums you can compare.

## Norton blocks setup, or Pronto opens and closes after a minute

Norton can run new, unsigned programs in a sandbox, a separate copy of your PC, before it trusts them. We saw this with Norton 360 on one PC:

- **Setup seems to run, but nothing is installed,** or Windows says "Access is denied". Running `OpenProntoSetup.exe` again later worked for us.
- **Pronto opens, closes after about a minute, then opens again.** The first window is Norton's temporary copy, so chats you type there are lost. Use the second one.

If you downloaded Pronto from [this project's releases](https://github.com/pranavsaigandikota/OpenPronto/releases/latest) and trust it, add an exception in Norton's settings for this one file, with your own Windows user name:

`C:\Users\YOUR-NAME\AppData\Local\OpenPronto\OpenPronto.exe`

Norton then checks that file less strictly. Leave Norton itself on.

## Setup fails or stops halfway

The message names the step that failed, and the log says why: `%LOCALAPPDATA%\OpenPronto\logs\setup.log`. Fix that, for example a lost connection or a full disk, then open **OpenPronto** again and setup carries on.

## Pronto doesn't answer, or says it can't reach the model

1. Check that Ollama is running. Its icon is in the tray, or open it from the Start menu.
2. Open **Tools & MCP** and check that a model is downloaded. **Benchmark PC & recommend** can pick one.

## Replies are very slow

- Turn **Think** off for everyday questions.
- Pick a smaller model. See [On a low-end PC](LOW_END_PC.md).
- Close games and other programs that use the graphics card. The sidebar shows memory use.

## Pronto doesn't hear me

Ask **“Why can't you hear me?”**, or open **Settings → Microphone**. The bar should move while you talk. **Find my mic** tries each microphone while you speak. On Automatic, Pronto leaves a microphone that is completely silent. Press **Ctrl+Alt+M** in case the microphone is muted, and use **Ctrl+Alt+Space** to talk without the wake phrase.

## The Pronto window is gone

Pronto keeps running in the tray. Press **Ctrl+Alt+J** to bring it back.

## Pronto is doing something I don't want

Press **Ctrl+Alt+X** to stop everything. **History** can undo recorded file changes, unless the file changed again afterwards.

## Pronto can't see my screen

Turn on **Computer → Senses → Screen awareness**, and download a model that can see pictures. Pronto switches to it for that question.

## A file task came out wrong

Small models make mistakes, and [our tests](../benchmarks/README.md) show how often. Use a larger model, give the full path, and ask for one change at a time.

## The drive is full, or models are on the wrong drive

Open **Tools & MCP → Where models are installed → Change…** and choose another drive. Leave **Copy the models I have** ticked so you don't download them again. Ollama restarts, and your old folder stays until you delete it yourself. An external drive works, but models load more slowly, and it has to be plugged in. If it isn't, Pronto starts without those models and finds them again after you plug it in and restart Pronto.

## Gmail or another service asks me to sign in again

Open **Tools & MCP**, find the service under **Connected MCP servers** and press **Sign in**. If Gmail does this every week, your Google project is still in testing, and Google ends such sign-ins after seven days. In [Google Cloud](https://console.cloud.google.com/auth/audience), open **Audience** and press **Publish app**. It stays yours alone; you don't need Google's review for your own account.

## An MCP server says a key or token is missing

A server on your PC gets the variables in its own settings (`env` in the JSON you import), but not the keys and tokens in Pronto's environment. Add the key to the server's settings. Or name it in the environment variable `PRONTO_PASS_ENV`, for example `setx PRONTO_PASS_ENV "GITHUB_TOKEN"` in PowerShell, and restart Pronto. That passes it to every server and approved command.

## Something else

[Report it](https://github.com/pranavsaigandikota/OpenPronto/issues/new/choose) with your Pronto version, your model, and the files from `%LOCALAPPDATA%\OpenPronto\logs`. Remove anything private first.
