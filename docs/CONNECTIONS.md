# Connect the services you use

[Back to the README](../README.md)

Open **Tools & MCP** and search under **Connect a service**. The [catalog](https://pranavsaig.dev/OpenPronto/skills/) lists them all.

| Kind of service | What you do | Examples |
| --- | --- | --- |
| With its own sign-in page | Press **Connect** and sign in there. Pronto never sees your password. | Todoist, Notion, Linear, Jira, Dropbox, Canva, Cal.com, Sentry |
| Google | Register your own copy of Pronto once, as in the [Gmail guide](GMAIL.md). The same file is used for Calendar and Drive. | Gmail, Google Calendar, Google Drive |
| With an access token | Paste a token from the service | GitHub, Supabase, Home Assistant |
| Without an account | Press **Add** | Library docs, Microsoft Learn, GitHub explained, Hugging Face |
| Any other MCP server | **Add MCP server**, then its address or command | |

## What we really tried

- **Used for real:** Gmail.
- **Connected and got a real answer, without a whole job:** Library docs, Microsoft Learn, GitHub explained, Hugging Face.
- **Not tried with an account:** everything else. Pronto finds each service's sign-in page and can start the sign-in, but a service may still refuse an app it doesn't know. If one does, please [tell us](https://github.com/pranavsaigandikota/OpenPronto/issues).

## What Pronto may do there

Every change asks you first. For each service you can choose **Read only**, or switch single tools off. A service's tools are offered to the model only when your request fits it, because small models get lost in long lists.

What you ask of a service goes to that service. What comes back stays on your PC, unless you turned on a cloud model and allowed it to see text from your services. Sign-ins are encrypted for your Windows account.

**Left out on purpose:** payment services such as Stripe and PayPal. A small model shouldn't move money.

**Can't be added this way yet:** Slack, Asana, HubSpot and Box accept only apps they have registered themselves. Zapier or IFTTT may reach them.

## Home Assistant

1. In Home Assistant, add the integration **Model Context Protocol Server** and choose which devices it may use.
2. In your profile, under **Security**, create a long-lived access token.
3. In Pronto, press **Connect** next to Home Assistant, and give its address and the token.

Pronto accepts an address without https only inside your home network, so the token doesn't cross the internet unprotected.
