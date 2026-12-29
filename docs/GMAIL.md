# Connect Gmail

[Back to the README](../README.md)

Google lets an app read mail only if somebody registered it. Pronto has no server and no company behind it, so you register your own copy. It is free and you do it once.

1. In Pronto, open **Tools & MCP**, find **Gmail** and press **Connect**.
2. Press **Open Google's setup page** and sign in with the account whose mail you want. Keep **Desktop app**, accept Google's terms, and press **Continue**.
3. Download the client file. Its name ends in `.json`.
4. Back in Pronto, press **Choose the file…** and pick it. Google's sign-in page opens. Google warns that it hasn't verified the app; that app is yours. Afterwards you can delete the downloaded file: Pronto keeps its own encrypted copy.

## Try it

Ask “Do I have unread mail?”, “How much is my power bill? It's in my email.”, or “Reply to Ana's email: Friday works.”

**What Pronto can do:** search and read mail, write and change drafts, add and remove labels, and move a conversation to Trash. It asks before every change. It can't send or delete for good.

**Where your mail goes:** from Google to your PC, and to the model that answers. With a local model it stays on your PC. If you turned on a cloud model, that service sees the mail Pronto reads. Your sign-in is encrypted for your Windows account. To disconnect, remove Gmail under **Tools & MCP**, and take away access in your [Google account](https://myaccount.google.com/connections).

## Calendar and Drive

When Gmail is connected, **Google Calendar** and **Google Drive** use the same client file: press **Connect** and sign in. We haven't tried these two with an account yet. If Google says that an API is not enabled, open the link in its message, enable it, and try again.

## If Gmail asks you to sign in every week

Your Google project is still in testing, and Google ends such sign-ins after seven days. [How to fix it](TROUBLESHOOTING.md#gmail-or-another-service-asks-me-to-sign-in-again)
