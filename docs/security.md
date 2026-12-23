# Security

The server holds the keys to one Garmin account: it can read all health and
activity data and it can change and delete things. This page covers what to
protect and how.

[standards.md](standards.md) says which security baseline the project follows and where it differs.

## What to protect

| What | Where | Why |
|---|---|---|
| Garmin tokens | `GARMINTOKENS` directory (default `~/.garminconnect`) | Long-lived login. Anyone with a copy has the account, without password or MFA. |
| URL secret / bearer token | environment file or secret file | Whoever has it can use every tool. |
| The HTTP port | `GARMIN_MCP_HOST:GARMIN_MCP_PORT` | Without a token or URL secret it is open to everyone who can reach it. |

The token directory is created with owner-only permissions. Keep it out of
synced and shared folders and out of backups that others can read. Never
commit tokens, the environment file or secret files to a repository.

## Exposure tier

- **Default: offline.** Over stdio, or over HTTP on loopback, nothing outside
  the machine can reach the server.
- **Public** as soon as a reverse proxy or tunnel puts it on the internet, for
  example for a claude.ai connector. Then all of this page applies: TLS in
  front, `GARMIN_MCP_REQUIRE_AUTH=true`, and the bearer token rather than the
  URL secret whenever the client can send a header.

Only the MCP endpoint, `/health`, `/healthz` and `/readyz` need to be reachable; with
[OAuth](oauth.md) also `/.well-known/`, `/authorize`, `/token`, `/register`,
`/revoke`, `/signin/` and `/assets/`. The
[admin pages](admin.md) have an address of their own; keep it internal.

## Never serve HTTP beyond loopback without authentication

Over stdio nothing listens on the network; no extra protection is needed.

Over HTTP the server binds to `127.0.0.1` by default. As soon as it is
reachable from another machine (a non-loopback `GARMIN_MCP_HOST`, a reverse
proxy, a tunnel such as Tailscale Funnel) it must have a bearer token or a URL
secret. Set `GARMIN_MCP_REQUIRE_AUTH=true` so a configuration mistake stops
the server instead of exposing the account; the Docker image and the systemd
example do this.

Always put TLS in front (reverse proxy or tunnel). Both secrets travel with
every request and are readable on the wire over plain HTTP.

Traffic that is recorded today can be decrypted later, so let the proxy offer the hybrid
key exchange `X25519MLKEM768`. Caddy 2.10 or newer does this by default (do not set
`curves`); nginx does with OpenSSL 3.5 or newer. Towards Garmin the server's own Python
decides: `python -c "import ssl; print(ssl.OPENSSL_VERSION)"` should show 3.5 or newer.

## Bearer token or URL secret?

**Bearer token** (`GARMIN_MCP_HTTP_TOKEN`) is the better mechanism: the secret
travels in a header, which proxies and browsers do not log or store. Use it
whenever the client can send a custom header (Claude Code, Claude Desktop with
a remote server entry, the MCP Inspector, SDK clients).

**URL secret** (`GARMIN_MCP_URL_SECRET`) is for clients that only accept a URL,
such as claude.ai custom connectors. The MCP endpoint is then
`https://host/<secret>/mcp`, and any other path is a `404` that does not
reveal whether a secret is configured. A URL is easier to leak than a header,
so:

- Do not paste the URL into chats, tickets or screenshots.
- Keep it out of proxy access logs. The examples in
  [`deploy/reverse-proxy/`](../deploy/reverse-proxy/) do this. The server
  itself writes `<secret>` in place of the real value in its own log.
- Use a long random value: `openssl rand -hex 32`.

Both are compared in constant time, and both can be combined. Neither applies
to `/health`, `/healthz` and `/readyz`, which only report "up" and "logged in".

## OAuth sign-in

With `GARMIN_MCP_PUBLIC_URL` every client gets its own token, with its own
rights, that you can end on its own ([oauth.md](oauth.md)). Prefer it over a
shared secret when a client supports it. What to protect in addition:

- `GARMIN_MCP_STORE_KEY_FILE`: decrypts the Garmin sessions. Keep it apart from
  the store and its backups.
- The access store (`<state directory>/access`): codes and tokens are in it as
  hashes only, but it holds the encrypted sessions and who has access.

The sign-in page refuses after 10 failed attempts in 10 minutes from one
address, and after 5 in 15 minutes for one Garmin account.

## Failed sign-ins

A wrong bearer token or URL secret is counted per client address (an IPv6 /64
counts as one client). After 10 failures in 10 minutes, further wrong attempts
get `429` with `Retry-After` until the window ends. Requests without a token,
and paths too short to be a secret, are not counted: normal clients make those.

The right secret keeps working, also from a throttled address, because
clients of a hosted service such as claude.ai share addresses and a stranger
could otherwise lock you out. The length of the secret is what keeps a guesser
out, so use a long random value for the bearer token too.

Each failure is one line on stderr (the journal, for the systemd unit), with
the address and never the value that was tried:

```
HTTP auth failed from 203.0.113.7: wrong bearer token
HTTP auth throttled for 203.0.113.7: too many failures
```

To block such clients at the firewall, a fail2ban filter for the systemd unit:

```ini
[Definition]
failregex = ^.*HTTP auth failed from <ADDR>: wrong (?:bearer token|URL secret|personal address|sign-in)$
journalmatch = _SYSTEMD_UNIT=slurp-garmin-mcp.service
```

Do not ban the address ranges of the hosted services you connect from.

The address is the real client only when the server trusts its proxy. uvicorn
reads `X-Forwarded-For` from loopback by default; in a container the proxy
connects from another address, so set `FORWARDED_ALLOW_IPS` to that address
before you act on these lines. Without it all clients share the proxy's
address, and a ban would hit the proxy.

## Rotating a secret

1. Write the new value to the environment or secret file.
2. Restart the service.
3. Update the URL or header in each client.

The old value stops working at the restart. Rotate when a URL has been shared
by accident, and when someone who knew it should no longer have access.

To cut off access to Garmin itself, change the Garmin password; that
invalidates the saved tokens. Then run `garmin-mcp-auth --force-reauth`.

## Limit what a client can do

- `GARMIN_TOOL_PROFILE`, `GARMIN_ENABLED_TOOLS` and `GARMIN_DISABLED_TOOLS`
  decide which tools exist at all
  ([configuration.md](configuration.md#tool-filtering)). A read-only setup
  disables every tool marked `write` in [tools.md](tools.md).
- Write tools carry MCP annotations (`readOnlyHint`, `destructiveHint`), so
  clients can ask for confirmation before a change.
- `delete_activity` needs a second call with `confirm=true`.

## Service hardening

The systemd unit in [`deploy/systemd/`](../deploy/systemd/) runs as its own
user without a login shell, with a read-only file system apart from its state
directory, no access to `/home`, no new privileges and no capabilities. The
Docker image runs as a non-root user; the compose file adds a read-only root
file system and drops all capabilities.

## Reporting a vulnerability

See [SECURITY.md](../SECURITY.md).
