# Admin pages

A small web interface for whoever runs the server: is it signed in to Garmin,
which apps are connected, and changing that. It shows no Garmin data. English
and Dutch, also on a phone. Off by default; it needs the
[OAuth sign-in](oauth.md).

The pages have a listen address of their own. The public address answers `404`
to them, so they stay internal while `/mcp` is public.

## Turn it on

1. Set, next to the settings of the OAuth sign-in:

   ```
   GARMIN_MCP_ADMIN_LISTEN=127.0.0.1:8001
   GARMIN_MCP_ADMIN_URL=https://garmin-admin.example.com
   ```

2. Set the password, as the service user and with the service's settings
   ([how](oauth.md#admit-someone)). It asks for the password, so it needs a
   terminal (`systemd-run --pty` instead of `--pipe`):

   ```bash
   garmin-mcp-access admin-password
   ```

3. Restart the service and publish the address on your private network only.

`GARMIN_MCP_ADMIN_URL` is the exact origin you type in the browser; requests
for any other host name are refused. Without it the pages only work on the
machine itself, for example through `ssh -L 8001:127.0.0.1:8001 server`, at
`http://127.0.0.1:8001`.

## Keep it internal

Give the pages a site of their own that only listens on the private network.
With Caddy, `bind` takes the server's private address:

```
garmin.example.com {
	reverse_proxy 127.0.0.1:8000
}

garmin-admin.example.com {
	bind 192.0.2.10
	reverse_proxy 127.0.0.1:8001
}
```

With Tailscale, `tailscale serve` publishes a port inside the tailnet only;
never use `tailscale funnel` for the admin port.

Do not add the admin address to the public site as a path: the pages expect
their own host name.

## What you can do

- See whether the server is signed in to Garmin, the last successful and the
  last failed call since the start, and the version.
- Sign the server's own account in to Garmin again, with the verification code.
  It works at once; no restart. A failed attempt leaves the old session alone.
- Make an invitation code or a personal address.
- Per connection: rights, last use, switch between reading and writing, end it.
- Remove a person.
- Read the log of sign-ins, refusals and changes.

## How it is protected

- One administrator password, apart from Garmin and from every app. Only a
  scrypt hash is stored. A new password ends all open sessions.
- After 5 wrong passwords in 15 minutes from one address, or 30 altogether, no
  password is tried any more until the 15 minutes are over. An open session
  goes on, but cannot confirm changes until then; `garmin-mcp-access` always
  can. Someone else on the private network can cause this too.
- A session ends after 30 minutes without use, 12 hours at most, and at a
  restart. A change asks for the password again when it was typed more than 10
  minutes ago.

Turn it off by removing `GARMIN_MCP_ADMIN_LISTEN` and restarting. Apps keep
working.
