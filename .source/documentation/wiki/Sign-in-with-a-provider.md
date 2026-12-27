# Sign-in with a provider

PrivateGlue can let people sign in through an OpenID Connect provider such as
[Pocket ID](https://pocket-id.org), Authentik, Keycloak or Microsoft Entra ID. It is off until
an administrator sets it up. Usernames and passwords keep working, so the sign-in page keeps
its username and password boxes next to the new button.

There are two parts, both needed:

1. An administrator [sets up the provider](#set-it-up), once.
2. Each person [links their account](#link-your-account), once.

## Before you start

- You open PrivateGlue on the address you will keep using, preferably `https://`.
- Your provider has its own `https://` address and you can sign in there.
- Behind a reverse proxy (Caddy, Nginx Proxy Manager, Traefik, nginx), PrivateGlue needs
  `TRUSTED_PROXIES=1` and `FORCE_HTTPS=true`, then a restart. Without them it hands your provider
  an `http://` address. See [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS).

## Set up Pocket ID first

Skip this if your provider already works.

Pocket ID signs people in with a **passkey** instead of a password:

- Passkeys only work over `https://` (or on `localhost`). Give Pocket ID its own address, for
  example `https://id.example.com`, and set that as `APP_URL` in Pocket ID. Behind a reverse
  proxy, also set `TRUST_PROXY=true` there.
- A passkey can live in your phone, a password manager, Windows Hello or a security key.
  An app that only shows six-digit codes, such as Google Authenticator, cannot hold one.

Follow the [Pocket ID documentation](https://pocket-id.org/docs) to install it and add your
first passkey.

## Set it up

1. In PrivateGlue, open **Sign-in provider** in the menu and copy the callback URL. It should
   start with `https://`.
2. At your provider, make a new application (also called a client) with that callback URL.
   It needs a client secret. Note the client ID and the secret.

   In Pocket ID 3: **Administration > Clients > Add client**, choose **Confidential**, give it a
   name, paste the callback URL and choose **Create client**. A new client lets nobody sign in,
   so choose under **Who can sign in** which groups or users may.
3. Back in PrivateGlue, fill in the name for the button, the provider address (the issuer,
   for example `https://id.example.com`), the client ID and the secret. Tick **Show the button
   on the sign-in page** and save.

The provider address must use HTTPS. If it uses a certificate from your own certificate
authority, the server running PrivateGlue has to trust that authority: mount the CA bundle
into the container and set `REQUESTS_CA_BUNDLE` to its path.

## Link your account

Do this before you use the button on the sign-in page.

1. Sign in to PrivateGlue with your username and password.
2. Open your **Profile** and choose **Link account**.
3. Type your PrivateGlue password, continue and sign in at the provider.

Sign out, then choose the button with your provider's name. You do not need to type a username
or password. If your browser fills in those boxes by itself, you can ignore them.
**Keep me signed in** works for this button too: tick it before you click. **Sign out** ends it.

PrivateGlue never matches people by email address or username. An account is only tied to a
provider account by linking it, or because PrivateGlue made it (see below).

## New users

By default only linked accounts can sign in this way. With **Make accounts for new
people**, everyone your provider lets into the application gets an account, read-only or
editor. Every account can read all stored passwords, so limit at the provider who may use the
application (Pocket ID: allowed user groups).

Such an account has no password of its own. An administrator can set one under **Users**. Until
then it cannot do things that ask for the password, such as making an AI agent token, restoring a
backup or using the [browser extension](Browser-extension).

## Two-factor sign-in

If you use [two-factor sign-in](Two-factor-sign-in), PrivateGlue still asks for its code after
the provider. When your provider already asks for a passkey or a second factor, you can tick
**Skip the two-factor code**. Signing in through the provider then skips the code.
AI agent tokens of an account that must use two-factor sign-in still wait until that account
has set it up.

## If the provider is down

Sign in with your username and password. PrivateGlue keeps at least one administrator with a
password for this reason. Removing someone at the provider stops them signing in through it, but
their PrivateGlue account and password stay: delete the user under **Users** too.

## When it does not work

PrivateGlue shows a message on the page, and most failures are also written to the
[activity log](Activity-log).

| What you see | What to do |
|---|---|
| `invalid_request` ... `insecure protocol` | The callback address starts with `http://`. Behind a reverse proxy, set `TRUSTED_PROXIES=1` and `FORCE_HTTPS=true`, restart and register the `https://` address at the provider. If you really use plain http on a network you trust, Pocket ID needs `ALLOW_INSECURE_CALLBACK_URLS=true`. |
| `access_denied` | The sign-in was cancelled at the provider. Try again. |
| An error page at the provider about access | Your user may not use this application. In Pocket ID, check **Who can sign in** on the client. |
| An error page at the provider about the callback URL | The callback URL there differs from the one on the **Sign-in provider** page. Copy it again. |
| No PrivateGlue user is linked to that account yet | [Link your account](#link-your-account) first. |
| The provider could not be reached | The PrivateGlue server itself must be able to open the provider's address. Check DNS and firewall from that machine. |
| The provider's HTTPS certificate is not trusted | See `REQUESTS_CA_BUNDLE` under [Set it up](#set-it-up). |
| The clocks do not agree | Set the time on both servers, preferably with NTP. |

If the callback address has the wrong host name, check the proxy passes the `Host` header on,
see [Reverse proxy and HTTPS](Reverse-proxy-and-HTTPS).
