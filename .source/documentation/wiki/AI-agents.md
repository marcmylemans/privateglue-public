# AI agents (MCP)

AI tools can look things up in your PrivateGlue: "which switch is in rack A?", "where is the runbook for the firewall?", "what runs out this month?". They do that over MCP (Model Context Protocol), a standard that many AI tools speak.

An agent can only read. It cannot add, change or delete anything. **It is off until an administrator turns it on.**

## Before you turn it on

- **What an agent reads leaves your network.** It is sent to the company that runs the AI tool. That includes the names of your devices, your notes and, if you share them, secrets.
- **An agent can be tricked by text it reads.** A note or a device field can contain text written to mislead it. PrivateGlue tells the agent that what it returns is information and not instructions, which lowers the risk and does not remove it.

That is why secrets are a separate decision, per credential.

## Turn it on (administrators)

Open **Administration > AI agents (MCP)**.

1. **Let AI agents connect.** Agents can then read devices, notes and dates to watch. They only see the credentials someone shared with them (see below): a credential that is not shared does not exist for an agent, not even its title or username.
2. **Allow agents to read secrets that were shared with them.** Optional. Without it no agent can read any secret.

The same page shows the address to connect to, every token of every user with a **Revoke** button, and the last 20 calls.

## Make a token (everyone)

Each person connects their own AI tool with their own token.

1. Open the menu with your name and choose **Profile & password**.
2. Under **Access for AI agents**, click **New token**.
3. Give it a name you will recognise ("Laptop"), pick an end date, and decide whether this token may read secrets.
4. Confirm with your password, and your two-factor code if you use one.
5. **Copy the token now.** It is shown once.

In your AI tool, add PrivateGlue as a remote MCP server with:

- the address `https://<your PrivateGlue>/mcp`
- the header `Authorization: Bearer <your token>`

A token acts as you. You can have 10. It stops working when it reaches its end date, when you revoke it, and when your password, your role or your two-factor sign-in changes. When two-factor sign-in is required for you and you have not set it up, the token is paused until you do.

## Share a credential with agents

Tick **AI agents may read this** on a credential (edit the credential) to show it to agents: its title, username, address, tags and devices. Credentials without the tick stay invisible to agents, in lists, in search and on a device.

Its secret (password, one-time code, extra fields) is only readable by an agent when all of these hold:

1. An administrator turned on both switches.
2. The token was made with "may read secrets".
3. The credential itself is ticked **AI agents may read this** (edit the credential).

A shared credential shows **Shared with AI agents** on its page and an icon in the list, so nobody forgets which ones are shared.

Even for a shared credential an agent never gets:

- the secret behind a one-time code (it gets the current code),
- previous passwords,
- the notes of a credential,
- the licence key of a device.

## Which AI tools work

A tool has to let you add a remote MCP server with a header. At the time of writing that is the case for most AI coding tools that run on your own computer.

Tools that only sign in with OAuth cannot connect yet. That includes the custom connectors of some chat apps. Those also call from the vendor's own servers, so your PrivateGlue would have to be reachable from the internet.

## Keeping an eye on it

- Every call an agent makes is in [Activity](Activity-log), with the name of the token.
- When an agent reads a secret, that shows in the credential's own activity, with which field was read.
- Revoke a token at any time: your own in your profile, anyone's on the admin page.

## For whoever runs the server

Two settings overrule the switches in the app. See [Configuration](Configuration).

- `MCP=never` turns the whole feature off.
- `MCP_SECRETS=never` keeps agents from reading secrets, whatever the switch says.

In the demo the feature stays off.
