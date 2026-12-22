"""garmin-mcp-access: admit people and manage connections on the server."""

import argparse
import getpass
import sys
from datetime import datetime

from garmin_mcp.access.settings import load_settings
from garmin_mcp.access.store import SERVER_PERSON, Store

ADMIN_PASSWORD_MIN_LENGTH = 12


def _when(seconds: int | None) -> str:
    return "never" if seconds is None else datetime.fromtimestamp(seconds).strftime("%d-%m-%Y %H:%M")


def _rights(can_write) -> str:
    return "read and write" if can_write else "read only"


def _days(value: str) -> int:
    days = int(value)
    if not 1 <= days <= 3650:
        raise argparse.ArgumentTypeError("must be 1 to 3650")
    return days


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="garmin-mcp-access",
        description="Admit people to a Slurp garmin-mcp HTTP server and manage their "
        "connections. Uses the server's own settings (GARMIN_MCP_PUBLIC_URL, "
        "GARMIN_MCP_STORE_KEY_FILE, GARMIN_MCP_STORE_DIR); changes count at once.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    invite = commands.add_parser("invite", help="make a one-time invitation code")
    invite.add_argument("--label", required=True, help="who or what it is for")
    invite.add_argument(
        "--person",
        help="for a person who is signed in already (see `list`); "
        f"'{SERVER_PERSON}' is the server's own Garmin account",
    )
    invite.add_argument("--read-only", action="store_true")
    invite.add_argument("--days", type=_days, default=7, help="valid for this long (default 7)")

    address = commands.add_parser(
        "address", help="make a personal address, for an app that cannot sign in"
    )
    address.add_argument("--label", required=True)
    address.add_argument("--person", default=SERVER_PERSON)
    address.add_argument("--read-only", action="store_true")
    address.add_argument("--days", type=_days, help="ends after this long (default: no end)")

    commands.add_parser("list", help="show people, connections and open invitations")
    log = commands.add_parser("log", help="show sign-ins and refusals")
    log.add_argument("--limit", type=int, default=50)

    rights = commands.add_parser("rights", help="change what a connection may do")
    rights.add_argument("connection")
    rights.add_argument("rights", choices=("read", "write"))

    revoke = commands.add_parser("revoke", help="end a connection or withdraw an invitation")
    revoke.add_argument("id")

    commands.add_parser(
        "admin-password", help="set the password of the admin pages (asks for it)"
    )

    remove = commands.add_parser(
        "remove-person", help="end all access of a person and delete their Garmin session"
    )
    remove.add_argument("person")
    return parser


def _list(store: Store) -> None:
    print("People")
    for row in store.people():
        print(f"  {row['id']}  {row['label']}")
    print("Connections")
    for row in store.grants():
        ends = f", ends {_when(row['expires_at'])}" if row["expires_at"] else ""
        print(
            f"  {row['id']}  {row['label']} ({row['kind']}), {row['person_label']}, "
            f"{_rights(row['can_write'])}, last used {_when(row['last_used_at'])}{ends}"
        )
    print("Open invitations")
    for row in store.open_invitations():
        print(
            f"  {row['id']}  {row['label']}, {_rights(row['can_write'])}, "
            f"valid until {_when(row['expires_at'])}"
        )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_settings()
        if settings is None:
            raise ValueError("GARMIN_MCP_PUBLIC_URL is not set, so signing in is off.")
        store = Store(settings.store_dir, settings.store_key)
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    person = getattr(args, "person", None)
    if person is not None and store.person(person) is None:
        print(f"No person {person}; see `garmin-mcp-access list`.", file=sys.stderr)
        return 1

    if args.command == "admin-password":
        password = getpass.getpass("New password (at least 12 characters): ")
        if len(password) < ADMIN_PASSWORD_MIN_LENGTH:
            print("Too short; nothing changed.", file=sys.stderr)
            return 1
        if getpass.getpass("Again: ") != password:
            print("Not the same; nothing changed.", file=sys.stderr)
            return 1
        store.set_admin_password(password)
        store.log("admin", "admin-password")
        print("Done. Open admin pages have to sign in again.")
    elif args.command == "invite":
        _, code = store.create_invitation(args.label, not args.read_only, args.days, person)
        print(f"Address to connect: {settings.resource}")
        print(f"Invitation code:    {code}")
        print(f"Works once, within {args.days} days. It is not shown again.")
    elif args.command == "address":
        _, secret = store.create_address(person, args.label, not args.read_only, args.days)
        print(f"{settings.resource}/{secret}")
        print("Whoever has this address has access. It is not shown again.")
    elif args.command == "list":
        _list(store)
    elif args.command == "log":
        for row in store.events(args.limit):
            print(f"{_when(row['at'])}  {row['kind']}  {row['detail']}")
    else:
        if args.command == "rights":
            done = store.set_rights(args.connection, args.rights == "write")
        elif args.command == "revoke":
            done = store.revoke(args.id) or store.withdraw_invitation(args.id)
        else:
            try:
                done = store.remove_person(person)
            except OSError as exc:
                print(f"All access has ended, but files stayed behind: {exc}", file=sys.stderr)
                return 1
        if not done:
            print("Nothing changed: not found, or it cannot be removed.", file=sys.stderr)
            return 1
        store.log("admin", args.command)
        print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
