# Sign-in with OAuth

A client connects by address alone (`https://garmin.example.com/mcp`): it opens
a sign-in page, you say what it may do, and it gets its own token. Off by
default; the shared [URL secret and bearer token](security.md) keep working
next to it.

Nobody comes in by default. You admit each person with a one-time invitation.

## Turn it on

1. Run the server over streamable HTTP behind TLS ([deployment.md](deployment.md)).
   The proxy must pass every path to the server, not only `/mcp`. The examples
   in [`deploy/reverse-proxy/`](../deploy/reverse-proxy/) do.
2. Make a key. It encrypts the Garmin sessions of the people who sign in:

   ```bash
   (umask 077; openssl rand -hex 32 > /etc/slurp-garmin-mcp/store-key)
   ```

   The service user must be able to read it. Keep a copy outside the server's
   backups; without it, everyone signs in again.
3. Set, and restart the service:

   ```
   GARMIN_MCP_PUBLIC_URL=https://garmin.example.com
   GARMIN_MCP_STORE_KEY_FILE=/etc/slurp-garmin-mcp/store-key
   ```

The public address is the exact origin clients use, without a path. Changing it
ends all tokens, because each token is only valid for the address it was made for.

## Admit someone

`garmin-mcp-access` runs on the server, as the service user and with the
service's settings:

```bash
# Somebody with their own Garmin account
garmin-mcp-access invite --label "Friend"

# One more app for the account the server is already logged in to
garmin-mcp-access invite --label "My ChatGPT" --person server
```

Give the person the address and the code. In the client they add the address;
the sign-in page asks for the code, their Garmin e-mail address and password
(and Garmin's verification code), and whether the app may only read or also
write. With `--person server` the code is enough.

A person who signed in before needs no new invitation for the next app: the
same Garmin account is recognised.

| Command | Does |
|---|---|
| `invite --label L [--person ID] [--read-only] [--days N]` | One-time code, valid 7 days by default |
| `address --label L [--person ID] [--read-only] [--days N]` | A personal address `/mcp/<secret>`, for a client that cannot sign in |
| `list` | People, connections with rights and last use, open invitations |
| `rights ID read\|write` | Change what a connection may do; the client stays connected |
| `revoke ID` | End one connection or withdraw an invitation |
| `remove-person ID` | End all access of a person; deletes their Garmin session and downloads |
| `log` | Sign-ins and refusals |
| `admin-password` | Set the password of the [admin pages](admin.md) |

Changes count at the next request; no restart is needed.

With systemd, for example:

```bash
sudo systemd-run --pipe --wait --uid=garmin-mcp -p EnvironmentFile=/etc/slurp-garmin-mcp/env \
  -E STATE_DIRECTORY=/var/lib/slurp-garmin-mcp \
  /opt/slurp-garmin-mcp/venv/bin/garmin-mcp-access list
```

## How it works

- The server is both the OAuth resource server and its own small authorization
  server: protected resource and authorization server metadata, dynamic client
  registration, authorization code with PKCE (S256), refresh and revocation.
  Client ID metadata documents are not supported; clients fall back to
  registration.
- Garmin gives OAuth to approved business partners only. The page therefore
  signs in to Garmin the way `garmin-mcp-auth` does. The password goes to
  Garmin once and is never stored; the resulting session is stored encrypted.
- Access tokens last an hour, refresh tokens 90 days from their last use. A
  refresh token is replaced on use. When an old one comes back after a minute,
  or two copies of a connection both go on refreshing, the whole connection
  ends (`token_reused` in the log) and the app has to connect again.
- Codes go only to `claude.ai`, `claude.com`, `chatgpt.com` and the user's own
  computer (loopback), plus the hosts in `GARMIN_MCP_OAUTH_REDIRECT_HOSTS`.
- A read-only connection does not see write tools and cannot call them. The
  split is the `readOnlyHint` in [tools.md](tools.md).
- Each request uses the Garmin session of its own token. Files that tools save
  go to a directory per person.

## Limits

- The sign-in limits count per client address. The proxy must pass it on in
  `X-Forwarded-For`, and when it does not connect over loopback its address
  belongs in `FORWARDED_ALLOW_IPS` ([security.md](security.md)).
  Never set that to `*`: visitors could then make up their address. Without a
  client address only the limit per Garmin account applies.
- One server process: sign-ins under way live in memory. A restart ends them;
  connected clients notice nothing.
- `GARMIN_TZ` and the tool profile are the same for everyone.
- `/readyz` is about the server's own account only.
