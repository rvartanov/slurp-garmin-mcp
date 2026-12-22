"""What the admin pages look like: plain HTML, no scripts, Dutch and English."""

from datetime import datetime
from html import escape

from starlette.requests import Request
from starlette.responses import HTMLResponse

from garmin_mcp import local_time
from garmin_mcp.access.pages import language, page
from garmin_mcp.access.store import SERVER_PERSON

TEXT = {
    "en": {
        "title": "Slurp administration",
        "sign_in": "Sign in",
        "sign_out": "Sign out",
        "password": "Administrator password",
        "back": "Back to the overview",
        "cancel": "Cancel",
        "confirm_title": "Is it you?",
        "confirm_lead": "Type the administrator password to go on.",
        "confirm": "Go on",
        "server_ready": "Slurp is signed in to Garmin",
        "server_pending": "Slurp is signing in to Garmin",
        "server_failed": "Slurp is not signed in to Garmin",
        "server_failed_hint": "Tools for this server's own account do not work until you sign in again.",
        "last_success": "Last successful call",
        "last_error": "Last failed call",
        "none_yet": "None since the start",
        "running_since": "Running since",
        "version": "Version",
        "address": "Address for apps",
        "renew": "Sign in to Garmin again",
        "connections": "Connections",
        "no_connections": "No app is connected yet.",
        "invitations": "Open invitations",
        "people": "People",
        "server_account": "This server's own account",
        "add": "Invite or add an app",
        "log": "Log",
        "read": "Read only",
        "write": "Read and write",
        "last_used": "Last used",
        "never": "Never used",
        "valid_until": "Valid until",
        "no_end": "No end date",
        "since": "Connected since",
        "account": "Garmin account",
        "kind": "How",
        "kind_oauth": "Signed in",
        "kind_address": "Personal address",
        "make_read": "Allow reading only",
        "make_write": "Allow writing too",
        "end": "End this connection",
        "end_hint": "The app stops working at once. To use it again, it has to connect again.",
        "withdraw": "Withdraw this invitation",
        "remove": "Remove this person",
        "remove_hint": "Ends all their connections and deletes their Garmin session and downloads from this server. Their Garmin account does not change.",
        "invite_title": "Invite or add an app",
        "label": "Name",
        "label_hint": "To recognise it in the overview, such as a person or an app.",
        "whose": "Whose Garmin account?",
        "new_person": "Somebody new, who signs in to Garmin",
        "how": "How do they connect?",
        "invitation": "Invitation code",
        "invitation_hint": "The app opens a sign-in page that asks for the code.",
        "by_address": "Personal address",
        "by_address_hint": "For an app that cannot sign in. Whoever has the address has access.",
        "rights": "What may they do?",
        "days": "Valid for how many days?",
        "days_hint": "For a personal address, leave empty for no end date.",
        "create": "Create",
        "invited_title": "The invitation is ready",
        "invited_lead": "Pass on the address and the code. The code works once, within {days} days, and is not shown again.",
        "code": "Invitation code",
        "address_title": "The address is ready",
        "address_lead": "Put this in the app. Whoever has it has access. It is not shown again.",
        "garmin_title": "Sign in to Garmin again",
        "garmin_lead": "Use the account this server already used: every connection to the server's own account goes along. The password goes to Garmin once and is not kept.",
        "email": "E-mail address",
        "garmin_password": "Garmin password",
        "garmin_code_lead": "Garmin sent a code to your phone or e-mail.",
        "garmin_code": "Verification code",
        "log_title": "Log",
        "log_empty": "Nothing yet.",
        "failed_title": "Not everything worked",
        "error_password": "That password is not right.",
        "error_throttled": "Too many wrong passwords. Wait fifteen minutes and try again.",
        "error_no_password": "No password has been set yet. Run “garmin-mcp-access admin-password” on the server.",
        "error_label": "Fill in a name.",
        "error_days": "Fill in 1 to 365 days.",
        "error_person": "This person no longer exists.",
        "error_address_person": "A personal address needs an account that is already signed in here. Pick one, or make an invitation code.",
        "error_files": "All access has ended, but files stayed behind in the access store on the server. Remove them there.",
        "error_input": "Fill in your Garmin e-mail address and password.",
        "error_code": "That code is not right. Try again.",
        "error_login": "Garmin refused this sign-in. Check the e-mail address and password.",
        "error_busy": "Garmin allows no more sign-ins right now. Wait a few minutes and try again.",
        "error_garmin": "Garmin did not answer as expected. Try again in a few minutes.",
        "error_pending": "A sign-in is still under way. Try again in a minute.",
        "call_auth": "Garmin refused the sign-in",
        "call_busy": "too many requests",
        "call_other": "no usable answer",
        "event_connected": "App connected",
        "event_disconnected": "App disconnected itself",
        "event_refused": "Refused",
        "event_garmin_error": "Problem at Garmin",
        "event_signed_in": "Signed in to Garmin",
        "event_code_reused": "Used code came back; connection ended",
        "event_token_reused": "Used token came back; connection ended",
        "event_admin": "Administration",
    },
    "nl": {
        "title": "Slurp-beheer",
        "sign_in": "Inloggen",
        "sign_out": "Uitloggen",
        "password": "Beheerderswachtwoord",
        "back": "Terug naar het overzicht",
        "cancel": "Annuleren",
        "confirm_title": "Ben jij het?",
        "confirm_lead": "Vul het beheerderswachtwoord in om verder te gaan.",
        "confirm": "Verder",
        "server_ready": "Slurp is ingelogd bij Garmin",
        "server_pending": "Slurp is bezig met inloggen bij Garmin",
        "server_failed": "Slurp is niet ingelogd bij Garmin",
        "server_failed_hint": "Tools voor het eigen account van deze server werken pas weer als je opnieuw inlogt.",
        "last_success": "Laatste gelukte aanroep",
        "last_error": "Laatste mislukte aanroep",
        "none_yet": "Nog geen sinds de start",
        "running_since": "Draait sinds",
        "version": "Versie",
        "address": "Adres voor apps",
        "renew": "Opnieuw inloggen bij Garmin",
        "connections": "Koppelingen",
        "no_connections": "Er is nog geen app gekoppeld.",
        "invitations": "Open uitnodigingen",
        "people": "Personen",
        "server_account": "Het eigen account van deze server",
        "add": "Uitnodigen of app toevoegen",
        "log": "Logboek",
        "read": "Alleen lezen",
        "write": "Lezen en wijzigen",
        "last_used": "Laatst gebruikt",
        "never": "Nooit gebruikt",
        "valid_until": "Geldig tot",
        "no_end": "Geen einddatum",
        "since": "Gekoppeld sinds",
        "account": "Garmin-account",
        "kind": "Hoe",
        "kind_oauth": "Ingelogd",
        "kind_address": "Persoonlijk adres",
        "make_read": "Alleen lezen toestaan",
        "make_write": "Ook wijzigen toestaan",
        "end": "Koppeling beëindigen",
        "end_hint": "De app werkt dan meteen niet meer. Om hem weer te gebruiken moet hij opnieuw koppelen.",
        "withdraw": "Uitnodiging intrekken",
        "remove": "Persoon verwijderen",
        "remove_hint": "Beëindigt alle koppelingen van deze persoon en verwijdert de Garmin-sessie en downloads van deze server. Het Garmin-account zelf verandert niet.",
        "invite_title": "Uitnodigen of app toevoegen",
        "label": "Naam",
        "label_hint": "Om hem in het overzicht te herkennen, zoals een persoon of een app.",
        "whose": "Van wie is het Garmin-account?",
        "new_person": "Iemand nieuw, die zelf bij Garmin inlogt",
        "how": "Hoe wordt er gekoppeld?",
        "invitation": "Uitnodigingscode",
        "invitation_hint": "De app opent een inlogpagina die om de code vraagt.",
        "by_address": "Persoonlijk adres",
        "by_address_hint": "Voor een app die niet kan inloggen. Wie het adres heeft, heeft toegang.",
        "rights": "Wat mag er?",
        "days": "Hoeveel dagen geldig?",
        "days_hint": "Bij een persoonlijk adres: leeg laten voor geen einddatum.",
        "create": "Aanmaken",
        "invited_title": "De uitnodiging is klaar",
        "invited_lead": "Geef het adres en de code door. De code werkt één keer, binnen {days} dagen, en is hierna niet meer te zien.",
        "code": "Uitnodigingscode",
        "address_title": "Het adres is klaar",
        "address_lead": "Zet dit in de app. Wie het heeft, heeft toegang. Het is hierna niet meer te zien.",
        "garmin_title": "Opnieuw inloggen bij Garmin",
        "garmin_lead": "Gebruik het account dat deze server al gebruikte: alle koppelingen met het eigen account van de server gaan mee. Het wachtwoord gaat één keer naar Garmin en wordt niet bewaard.",
        "email": "E-mailadres",
        "garmin_password": "Wachtwoord van Garmin",
        "garmin_code_lead": "Garmin heeft een code naar je telefoon of e-mail gestuurd.",
        "garmin_code": "Verificatiecode",
        "log_title": "Logboek",
        "log_empty": "Nog niets.",
        "failed_title": "Niet alles is gelukt",
        "error_password": "Dat wachtwoord klopt niet.",
        "error_throttled": "Te veel foute wachtwoorden. Wacht een kwartier en probeer het opnieuw.",
        "error_no_password": "Er is nog geen wachtwoord ingesteld. Voer op de server “garmin-mcp-access admin-password” uit.",
        "error_label": "Vul een naam in.",
        "error_days": "Vul 1 tot 365 dagen in.",
        "error_person": "Deze persoon bestaat niet meer.",
        "error_address_person": "Voor een persoonlijk adres is een account nodig dat hier al is ingelogd. Kies er een, of maak een uitnodigingscode.",
        "error_files": "Alle toegang is beëindigd, maar er zijn bestanden achtergebleven in de toegangsopslag op de server. Verwijder ze daar.",
        "error_input": "Vul je e-mailadres en wachtwoord van Garmin in.",
        "error_code": "Die code klopt niet. Probeer het opnieuw.",
        "error_login": "Garmin weigert deze aanmelding. Controleer het e-mailadres en wachtwoord.",
        "error_busy": "Garmin staat nu geen nieuwe pogingen toe. Wacht een paar minuten en probeer het opnieuw.",
        "error_garmin": "Garmin gaf geen bruikbaar antwoord. Probeer het over een paar minuten opnieuw.",
        "error_pending": "Er loopt nog een aanmelding. Probeer het over een minuut opnieuw.",
        "call_auth": "Garmin weigerde de aanmelding",
        "call_busy": "te veel verzoeken",
        "call_other": "geen bruikbaar antwoord",
        "event_connected": "App gekoppeld",
        "event_disconnected": "App heeft zichzelf ontkoppeld",
        "event_refused": "Geweigerd",
        "event_garmin_error": "Probleem bij Garmin",
        "event_signed_in": "Ingelogd bij Garmin",
        "event_code_reused": "Gebruikte code kwam terug; koppeling beëindigd",
        "event_token_reused": "Gebruikt token kwam terug; koppeling beëindigd",
        "event_admin": "Beheer",
    },
}

# What the log says, by the short text in the store.
DETAILS = {
    "en": {
        "signed in": "administrator signed in",
        "garmin sign-in renewed": "signed in to Garmin again",
        "admin-password": "new administrator password",
        "invite": "invited",
        "address": "personal address made",
        "end": "ended",
        "revoke": "connection or invitation ended",
        "rights": "rights changed",
        "read": "reading only",
        "write": "reading and writing",
        "remove-person": "person removed",
        "remove-person, files stayed behind": "person removed, files stayed behind",
        "login": "sign-in to Garmin",
        "invitation": "invitation code",
        "code": "verification code",
        "not admitted": "not invited",
        "personal address": "unknown personal address",
        "admin password": "wrong administrator password",
    },
    "nl": {
        "signed in": "beheerder ingelogd",
        "garmin sign-in renewed": "opnieuw ingelogd bij Garmin",
        "admin-password": "nieuw beheerderswachtwoord",
        "invite": "uitgenodigd",
        "address": "persoonlijk adres gemaakt",
        "end": "beëindigd",
        "revoke": "koppeling of uitnodiging beëindigd",
        "rights": "rechten gewijzigd",
        "read": "alleen lezen",
        "write": "lezen en wijzigen",
        "remove-person": "persoon verwijderd",
        "remove-person, files stayed behind": "persoon verwijderd, bestanden achtergebleven",
        "login": "aanmelding bij Garmin",
        "invitation": "uitnodigingscode",
        "code": "verificatiecode",
        "not admitted": "niet uitgenodigd",
        "personal address": "onbekend persoonlijk adres",
        "admin password": "verkeerd beheerderswachtwoord",
    },
}

_LIGHTS = {"ready": "ok", "pending": "warn", "failed": "bad"}
_CALLS = {
    "GarminConnectAuthenticationError": "call_auth",
    "GarminConnectTooManyRequestsError": "call_busy",
}


def when(seconds: float) -> str:
    """dd-mm-yyyy, 24 hours, in GARMIN_TZ or the server's own zone."""
    zone = local_time.user_timezone()
    return datetime.fromtimestamp(seconds).astimezone(zone).strftime("%d-%m-%Y %H:%M")


def _text(request: Request) -> dict[str, str]:
    return {key: escape(value) for key, value in TEXT[language(request)].items()}


def _render(
    request: Request, session, secure: bool, title: str, body: str, status=200, error=None
) -> HTMLResponse:
    """``title`` and ``body`` are HTML."""
    t = _text(request)
    top = f'<p><a href="/">{t["back"]}</a></p>\n' if session and title != t["title"] else ""
    alert = f'<p class="ds-banner slurp-error" role="alert">{t[error]}</p>\n' if error else ""
    out = ""
    if session:
        out = (
            f'<form method="post" action="/signout">{_csrf(session)}'
            f'<button class="ds-btn" type="submit">{t["sign_out"]}</button></form>'
        )
    html = f'{top}<div class="ds-header slurp-header"><h1>{title}</h1>{out}</div>\n{alert}{body}'
    return page(language(request), TEXT[language(request)]["title"], html, status, "", secure)


def _csrf(session) -> str:
    return f'<input type="hidden" name="csrf" value="{escape(session.csrf)}">'


def _form(session, action: str, body: str) -> str:
    return (
        f'<form method="post" action="{escape(action)}" class="slurp-form">'
        f"{_csrf(session) if session else ''}\n{body}\n</form>"
    )


def _button(text: str, value: str, primary: bool = False) -> str:
    look = "ds-btn ds-btn--primary" if primary else "ds-btn"
    return f'<button class="{look}" type="submit" name="action" value="{value}">{text}</button>'


def _field(name: str, label: str, hint: str = "", **attributes) -> str:
    extra = "".join(f' {k}="{escape(str(v))}"' for k, v in attributes.items())
    described = f' aria-describedby="{name}-hint"' if hint else ""
    note = f'<span class="ds-hint" id="{name}-hint">{hint}</span>' if hint else ""
    return (
        f'<div class="ds-field"><label class="ds-label" for="{name}">{label}</label>'
        f'<input class="ds-input" id="{name}" name="{name}"{described}{extra}>{note}</div>'
    )


def _choices(name: str, legend: str, options, chosen: str) -> str:
    rows = "".join(
        f'<label class="slurp-choice"><input type="radio" name="{name}" value="{escape(value)}"'
        f"{' checked' if value == chosen else ''}><span>{text}"
        + (f'<span class="ds-hint">{hint}</span>' if hint else "")
        + "</span></label>"
        for value, text, hint in options
    )
    return f"<fieldset><legend>{legend}</legend>{rows}</fieldset>"


def _facts(rows) -> str:
    return (
        '<dl class="slurp-facts">'
        + "".join(f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in rows)
        + "</dl>"
    )


def _health(t: dict, health) -> list[tuple[str, str]]:
    success = when(health.last_success) if health.last_success else t["none_yet"]
    failed = t["none_yet"]
    if health.last_error:
        failed = f"{when(health.last_error)}, {t[_CALLS.get(health.error, 'call_other')]}"
    return [(t["last_success"], success), (t["last_error"], failed)]


def _rights(t: dict, row) -> str:
    return t["write" if row["can_write"] else "read"]


def _person(t: dict, person_id: str, label: str) -> str:
    return t["server_account"] if person_id == SERVER_PERSON else escape(label)


def _tile(href: str, title: str, sub: str) -> str:
    return (
        f'<li><a class="ds-tile" href="{escape(href)}"><span class="ds-tile__title">{title}'
        f'<span class="ds-tile__sub">{sub}</span></span></a></li>'
    )


def _list(rows: list[str]) -> str:
    return f'<ul class="slurp-list">{"".join(rows)}</ul>'


def sign_in(request: Request, secure: bool, error: str | None, status: int) -> HTMLResponse:
    t = _text(request)
    body = _form(
        None,
        "/signin",
        _field(
            "password",
            t["password"],
            type="password",
            autocomplete="current-password",
            maxlength=256,
        )
        + f'<div class="slurp-actions">{_button(t["sign_in"], "signin", True)}</div>',
    )
    if error == "error_no_password":
        body = ""
    return _render(request, None, secure, t["title"], body, status, error)


def confirm(
    request: Request, session, secure: bool, carried: dict, error: str | None
) -> HTMLResponse:
    t = _text(request)
    hidden = "".join(
        f'<input type="hidden" name="{escape(k)}" value="{escape(v)}">' for k, v in carried.items()
    )
    body = f"<p>{t['confirm_lead']}</p>" + _form(
        session,
        request.url.path,
        hidden
        + _field(
            "admin_password",
            t["password"],
            type="password",
            autocomplete="current-password",
            maxlength=256,
        )
        + '<div class="slurp-actions">'
        f'<button class="ds-btn ds-btn--primary" type="submit">{t["confirm"]}</button>'
        f'<a class="ds-btn" href="/">{t["cancel"]}</a></div>',
    )
    status = {None: 200, "error_throttled": 429}.get(error, 400)
    return _render(request, session, secure, t["confirm_title"], body, status, error)


def overview(
    request: Request,
    session,
    secure: bool,
    *,
    version: str,
    started: float,
    address: str,
    state: str,
    health,
    people,
    grants,
    invitations,
) -> HTMLResponse:
    t = _text(request)
    hint = f'<p class="ds-hint">{t["server_failed_hint"]}</p>' if state == "failed" else ""
    look = "ds-btn ds-btn--primary" if state == "failed" else "ds-btn"
    parts = [
        '<section class="ds-card slurp-status">',
        f'<h2><span class="ds-light ds-light--{_LIGHTS[state]}" aria-hidden="true"></span>'
        f"{t['server_' + state]}</h2>{hint}",
        _facts(
            [
                *_health(t, health),
                (t["running_since"], when(started)),
                (t["version"], escape(version)),
                (t["address"], f"<code>{escape(address)}</code>"),
            ]
        ),
        f'<div class="slurp-actions"><a class="{look}" href="/garmin">{t["renew"]}</a>'
        f'<a class="ds-btn" href="/log">{t["log"]}</a></div></section>',
        f'<h2 class="ds-section-title">{t["connections"]}</h2>',
    ]

    def used(row) -> str:
        if not row["last_used_at"]:
            return t["never"]
        return f"{t['last_used']} {when(row['last_used_at'])}"

    if grants:
        parts.append(
            _list(
                [
                    _tile(
                        f"/connection/{g['id']}",
                        escape(g["label"]),
                        f"{_person(t, g['person_id'], g['person_label'])}<br>"
                        f"{_rights(t, g)} · {used(g)}",
                    )
                    for g in grants
                ]
            )
        )
    else:
        parts.append(f"<p>{t['no_connections']}</p>")
    parts.append(
        f'<p><a class="ds-btn ds-btn--primary" href="/invite">{t["add"]}</a></p>'
    )
    if invitations:
        parts.append(f'<h2 class="ds-section-title">{t["invitations"]}</h2>')
        parts.append(
            _list(
                [
                    _tile(
                        f"/connection/{i['id']}",
                        escape(i["label"]),
                        f"{_rights(t, i)} · {t['valid_until']} {when(i['expires_at'])}",
                    )
                    for i in invitations
                ]
            )
        )
    others = [p for p in people if p["id"] != SERVER_PERSON]
    if others:
        parts.append(f'<h2 class="ds-section-title">{t["people"]}</h2>')
        counts = {p["id"]: sum(g["person_id"] == p["id"] for g in grants) for p in others}
        parts.append(
            _list(
                [
                    _tile(
                        f"/person/{p['id']}",
                        escape(p["label"]),
                        f"{t['connections']}: {counts[p['id']]}",
                    )
                    for p in others
                ]
            )
        )
    return _render(request, session, secure, t["title"], "\n".join(parts))


def connection(request: Request, session, secure: bool, grant) -> HTMLResponse:
    t = _text(request)
    ends = when(grant["expires_at"]) if grant["expires_at"] else t["no_end"]
    used = when(grant["last_used_at"]) if grant["last_used_at"] else t["never"]
    rows = [
        (t["account"], _person(t, grant["person_id"], grant["person_label"])),
        (t["rights"], _rights(t, grant)),
        (t["kind"], t["kind_" + grant["kind"]]),
        (t["since"], when(grant["created_at"])),
        (t["last_used"], used),
    ]
    if grant["kind"] == "address":
        rows.append((t["valid_until"], ends))
    other = "read" if grant["can_write"] else "write"
    body = _facts(rows) + _form(
        session,
        f"/connection/{grant['id']}",
        f'<div class="slurp-actions">{_button(t["make_" + other], other)}'
        f"{_button(t['end'], 'end')}</div><p class=\"ds-hint\">{t['end_hint']}</p>",
    )
    return _render(request, session, secure, escape(grant["label"]), body)


def invitation(request: Request, session, secure: bool, row) -> HTMLResponse:
    t = _text(request)
    body = _facts(
        [(t["rights"], _rights(t, row)), (t["valid_until"], when(row["expires_at"]))]
    ) + _form(
        session,
        f"/connection/{row['id']}",
        f'<div class="slurp-actions">{_button(t["withdraw"], "end")}</div>',
    )
    return _render(request, session, secure, escape(row["label"]), body)


def person(request: Request, session, secure: bool, row, health) -> HTMLResponse:
    t = _text(request)
    body = _facts(_health(t, health)) + _form(
        session,
        f"/person/{row['id']}",
        f'<p>{t["remove_hint"]}</p><div class="slurp-actions">{_button(t["remove"], "remove")}</div>',
    )
    return _render(request, session, secure, escape(row["label"]), body)


def invite(
    request: Request, session, secure: bool, people, form: dict | None = None, error=None
) -> HTMLResponse:
    t = _text(request)
    form = form or {}
    accounts = [("", t["new_person"], "")] + [
        (p["id"], _person(t, p["id"], p["label"]), "") for p in people
    ]
    ways = [
        ("code", t["invitation"], t["invitation_hint"]),
        ("address", t["by_address"], t["by_address_hint"]),
    ]
    rights = [("read", t["read"], ""), ("write", t["write"], "")]
    body = _form(
        session,
        "/invite",
        _field("label", t["label"], t["label_hint"], maxlength=80, value=form.get("label", ""))
        + _choices("person", t["whose"], accounts, form.get("person", ""))
        + _choices("kind", t["how"], ways, form.get("kind", "code"))
        + _choices("access", t["rights"], rights, form.get("access", "read"))
        + _field(
            "days",
            t["days"],
            t["days_hint"],
            inputmode="numeric",
            maxlength=3,
            value=form.get("days", "7"),
        )
        + f'<div class="slurp-actions">{_button(t["create"], "create", True)}'
        f'<a class="ds-btn" href="/">{t["cancel"]}</a></div>',
    )
    return _render(
        request, session, secure, t["invite_title"], body, 400 if error else 200, error
    )


def invited(
    request: Request, session, secure: bool, url: str, code: str, days: int
) -> HTMLResponse:
    t = _text(request)
    body = f"<p>{t['invited_lead'].format(days=days)}</p>" + _facts(
        [
            (t["address"], f"<code>{escape(url)}</code>"),
            (t["code"], f"<code>{escape(code)}</code>"),
        ]
    )
    return _render(request, session, secure, t["invited_title"], body)


def address(request: Request, session, secure: bool, url: str) -> HTMLResponse:
    t = _text(request)
    body = f"<p>{t['address_lead']}</p>" + _facts(
        [(t["by_address"], f"<code>{escape(url)}</code>")]
    )
    return _render(request, session, secure, t["address_title"], body)


def garmin(
    request: Request, session, secure: bool, error: str | None = None, status: int = 200
) -> HTMLResponse:
    t = _text(request)
    if session.garmin is not None:
        lead = t["garmin_code_lead"]
        fields = _field(
            "code", t["garmin_code"], inputmode="numeric", autocomplete="one-time-code", maxlength=12
        )
    else:
        lead = t["garmin_lead"]
        fields = _field(
            "email", t["email"], type="email", autocomplete="off", maxlength=254
        ) + _field(
            "password", t["garmin_password"], type="password", autocomplete="off", maxlength=256
        )
    body = f"<p>{lead}</p>" + _form(
        session,
        "/garmin",
        fields
        + f'<div class="slurp-actions">{_button(t["sign_in"], "renew", True)}'
        + f"{_button(t['cancel'], 'cancel')}</div>",
    )
    return _render(request, session, secure, t["garmin_title"], body, status, error)


def log(request: Request, session, secure: bool, events) -> HTMLResponse:
    t = _text(request)
    known = DETAILS[language(request)]

    def detail(event) -> str:
        what, colon, rest = event["detail"].partition(": ")
        if event["kind"] not in ("admin", "refused"):
            return escape(event["detail"])
        return escape(known.get(what, what) + colon + rest)

    rows = "".join(
        f'<li class="ds-row"><span>{t.get("event_" + e["kind"], escape(e["kind"]))}'
        f"<small>{detail(e)}</small></span><time>{when(e['at'])}</time></li>"
        for e in events
    )
    body = f'<ul class="slurp-list">{rows}</ul>' if rows else f"<p>{t['log_empty']}</p>"
    return _render(request, session, secure, t["log_title"], body)


def failed(request: Request, session, secure: bool, error: str) -> HTMLResponse:
    return _render(
        request, session, secure, _text(request)["failed_title"], "", 500, error
    )
