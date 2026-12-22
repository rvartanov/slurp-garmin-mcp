"""The sign-in pages: plain HTML, no scripts, Dutch and English."""

from html import escape
from importlib.resources import files
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import HTMLResponse, Response

TEXT = {
    "en": {
        "title": "Connect Slurp to {client}",
        "unnamed": "an app without a name",
        "lead": "This gives {client} access to your Garmin data. You go back to {host}.",
        "expect": "Go on only if you just started this connection yourself.",
        "invitation": "Invitation code",
        "invitation_hint": "From the administrator of this server. Leave it empty if you signed in here before.",
        "invitation_open": "Not needed on this server; fill it in if you have one.",
        "garmin": "Your Garmin account",
        "garmin_hint": "Not needed if your code is for an account that is already signed in here. Your password goes to Garmin once and is not kept.",
        "email": "E-mail address",
        "password": "Password",
        "rights": "What may {client} do?",
        "read": "Read only",
        "read_hint": "Look at activities, sleep, health and training.",
        "write": "Read and write",
        "write_hint": "Also add, change and delete, such as workouts and activities.",
        "connect": "Connect",
        "cancel": "Cancel",
        "code_title": "Enter your Garmin code",
        "code_lead": "Garmin sent a code to your phone or e-mail.",
        "code": "Verification code",
        "confirm": "Confirm",
        "error_input": "Fill in an invitation code, or your Garmin e-mail address and password.",
        "error_garmin_needed": "This invitation needs your Garmin e-mail address and password too.",
        "error_invitation": "This invitation code is not valid. It may have been used or be too old; ask the administrator for a new one.",
        "error_login": "Sign-in failed. Check your e-mail address and password. If you have not signed in here before, you also need an invitation code.",
        "error_garmin": "Garmin did not answer as expected. Try again in a few minutes.",
        "error_busy": "Garmin allows no more sign-ins right now. Wait a few minutes and try again.",
        "error_code": "That code is not right. Try again.",
        "error_throttled": "Too many failed attempts. Wait ten minutes and try again.",
        "gone_title": "This sign-in has ended",
        "gone": "Go back to your app and connect again.",
        "part_of": "Part of MegaVibe",
    },
    "nl": {
        "title": "Slurp koppelen aan {client}",
        "unnamed": "een app zonder naam",
        "lead": "Hiermee krijgt {client} toegang tot je Garmin-gegevens. Je gaat terug naar {host}.",
        "expect": "Ga alleen verder als je deze koppeling net zelf bent begonnen.",
        "invitation": "Uitnodigingscode",
        "invitation_hint": "Van de beheerder van deze server. Laat leeg als je hier al eerder bent ingelogd.",
        "invitation_open": "Niet nodig op deze server; vul hem in als je er een hebt.",
        "garmin": "Je Garmin-account",
        "garmin_hint": "Niet nodig als je code hoort bij een account dat hier al is ingelogd. Je wachtwoord gaat één keer naar Garmin en wordt niet bewaard.",
        "email": "E-mailadres",
        "password": "Wachtwoord",
        "rights": "Wat mag {client}?",
        "read": "Alleen lezen",
        "read_hint": "Activiteiten, slaap, gezondheid en training bekijken.",
        "write": "Lezen en wijzigen",
        "write_hint": "Ook toevoegen, wijzigen en verwijderen, zoals workouts en activiteiten.",
        "connect": "Koppelen",
        "cancel": "Annuleren",
        "code_title": "Vul je Garmin-code in",
        "code_lead": "Garmin heeft een code naar je telefoon of e-mail gestuurd.",
        "code": "Verificatiecode",
        "confirm": "Bevestigen",
        "error_input": "Vul een uitnodigingscode in, of je e-mailadres en wachtwoord van Garmin.",
        "error_garmin_needed": "Bij deze uitnodiging zijn ook je e-mailadres en wachtwoord van Garmin nodig.",
        "error_invitation": "Deze uitnodigingscode is niet geldig. Misschien is hij gebruikt of te oud; vraag de beheerder om een nieuwe.",
        "error_login": "Inloggen is niet gelukt. Controleer je e-mailadres en wachtwoord. Ben je hier niet eerder ingelogd, dan heb je ook een uitnodigingscode nodig.",
        "error_garmin": "Garmin gaf geen bruikbaar antwoord. Probeer het over een paar minuten opnieuw.",
        "error_busy": "Garmin staat nu geen nieuwe pogingen toe. Wacht een paar minuten en probeer het opnieuw.",
        "error_code": "Die code klopt niet. Probeer het opnieuw.",
        "error_throttled": "Te veel mislukte pogingen. Wacht tien minuten en probeer het opnieuw.",
        "gone_title": "Deze aanmelding is afgelopen",
        "gone": "Ga terug naar je app en koppel opnieuw.",
        "part_of": "Onderdeel van MegaVibe",
    },
}

ASSETS = {
    "tokens.css": "ds/tokens.css",
    "base.css": "ds/base.css",
    "app.css": "app.css",
    # Copies of brand/icons/ (see brand/README.md) and the MegaVibe mark.
    **{
        name: f"icons/{name}"
        for name in (
            "favicon-16.png",
            "favicon-32.png",
            "apple-touch-icon.png",
            "icon-192.png",
            "icon-512.png",
            "icon-maskable-512.png",
            "icon.svg",
            "manifest.webmanifest",
            "megavibe.svg",
        )
    },
}
MEDIA_TYPES = {
    "css": "text/css",
    "png": "image/png",
    "svg": "image/svg+xml",
    "webmanifest": "application/manifest+json",
}


def language(request: Request) -> str:
    """The first of our languages in Accept-Language; English otherwise."""
    for part in request.headers.get("accept-language", "").split(","):
        code = part.partition(";")[0].strip().lower().partition("-")[0]
        if code in TEXT:
            return code
    return "en"


def asset(name: str) -> Response:
    path = ASSETS.get(name)
    if path is None:
        return Response(status_code=404)
    body = files("garmin_mcp.access").joinpath("web", path).read_bytes()
    return Response(
        body,
        media_type=MEDIA_TYPES[name.rpartition(".")[2]],
        headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )


def page(
    lang: str, title: str, body: str, status: int = 200, form_action: str = "", secure: bool = True
) -> HTMLResponse:
    """``form_action``: the origin the form ends at. Browsers apply the policy
    to the redirect after a form as well."""
    html = f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{escape(title)}</title>
<link rel="icon" href="/assets/icon.svg" type="image/svg+xml">
<link rel="icon" href="/assets/favicon-32.png" sizes="32x32" type="image/png">
<link rel="icon" href="/assets/favicon-16.png" sizes="16x16" type="image/png">
<link rel="apple-touch-icon" href="/assets/apple-touch-icon.png">
<link rel="manifest" href="/assets/manifest.webmanifest">
<meta name="theme-color" content="#05070f">
<link rel="stylesheet" href="/assets/tokens.css">
<link rel="stylesheet" href="/assets/base.css">
<link rel="stylesheet" href="/assets/app.css">
</head>
<body>
<main class="ds-main slurp-main" id="main">
<p class="ds-brand slurp-brand"><img src="/assets/icon.svg" alt="" width="40" height="40">Slurp</p>
{body}
</main>
<footer class="slurp-footer ds-muted">
<a href="https://megavibe.nl/"><img src="/assets/megavibe.svg" alt="" width="20" height="20">{TEXT[lang]["part_of"]}</a>
</footer>
</body>
</html>
"""
    headers = {
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'self'; img-src 'self'; manifest-src 'self'; base-uri 'none'; "
            f"frame-ancestors 'none'; form-action 'self' {form_action}".rstrip()
        ),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "same-origin",
        "Cache-Control": "no-store",
    }
    if secure:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return HTMLResponse(html, status_code=status, headers=headers)


def _error(text: dict, error: str | None) -> str:
    if error is None:
        return ""
    return f'<p class="ds-banner slurp-error" role="alert" id="error">{escape(text[error])}</p>'


def gone(request: Request, secure: bool) -> HTMLResponse:
    text = TEXT[language(request)]
    body = f"<h1>{escape(text['gone_title'])}</h1>\n<p>{escape(text['gone'])}</p>"
    return page(language(request), text["gone_title"], body, status=410, secure=secure)


def sign_in(
    request: Request,
    pending,
    *,
    open_sign_in: bool,
    secure: bool,
    error: str | None = None,
    status: int = 200,
    email: str = "",
    write: bool = False,
) -> HTMLResponse:
    lang = language(request)
    text = TEXT[lang]
    client = pending.client_name or text["unnamed"]
    host = urlsplit(str(pending.params.redirect_uri)).netloc
    title = text["title"].format(client=client)

    def choice(value: str, checked: bool, disabled: bool = False) -> str:
        return (
            f'<label class="slurp-choice"><input type="radio" name="access" value="{value}"'
            f"{' checked' if checked else ''}{' disabled' if disabled else ''}>"
            f"<span>{escape(text[value])}"
            f'<span class="ds-hint">{escape(text[value + "_hint"])}</span></span></label>'
        )

    write = write and pending.offers_write
    rights = choice("read", not write)
    if pending.offers_write:
        rights += choice("write", write)
    hint = text["invitation_open" if open_sign_in else "invitation_hint"]
    body = f"""<h1>{escape(title)}</h1>
<p>{escape(text["lead"].format(client=client, host=host))}</p>
<p>{escape(text["expect"])}</p>
{_error(text, error)}
<form method="post" action="/signin/{escape(pending.id)}" class="slurp-form">
<div class="ds-field">
<label class="ds-label" for="invitation">{escape(text["invitation"])}</label>
<input class="ds-input" id="invitation" name="invitation" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="60" aria-describedby="invitation-hint">
<span class="ds-hint" id="invitation-hint">{escape(hint)}</span>
</div>
<fieldset>
<legend>{escape(text["garmin"])}</legend>
<p class="ds-hint">{escape(text["garmin_hint"])}</p>
<div class="ds-field">
<label class="ds-label" for="email">{escape(text["email"])}</label>
<input class="ds-input" id="email" name="email" type="email" autocomplete="username" maxlength="254" value="{escape(email)}">
</div>
<div class="ds-field">
<label class="ds-label" for="password">{escape(text["password"])}</label>
<input class="ds-input" id="password" name="password" type="password" autocomplete="current-password" maxlength="256">
</div>
</fieldset>
<fieldset>
<legend>{escape(text["rights"].format(client=client))}</legend>
{rights}
</fieldset>
<div class="slurp-actions">
<button class="ds-btn ds-btn--primary" type="submit" name="action" value="connect">{escape(text["connect"])}</button>
<button class="ds-btn" type="submit" name="action" value="cancel">{escape(text["cancel"])}</button>
</div>
</form>"""
    return page(lang, title, body, status, pending.redirect_origin, secure)


def garmin_code(
    request: Request, pending, *, secure: bool, error: str | None = None, status: int = 200
) -> HTMLResponse:
    lang = language(request)
    text = TEXT[lang]
    body = f"""<h1>{escape(text["code_title"])}</h1>
<p>{escape(text["code_lead"])}</p>
{_error(text, error)}
<form method="post" action="/signin/{escape(pending.id)}" class="slurp-form">
<div class="ds-field">
<label class="ds-label" for="code">{escape(text["code"])}</label>
<input class="ds-input" id="code" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="12" autofocus>
</div>
<div class="slurp-actions">
<button class="ds-btn ds-btn--primary" type="submit" name="action" value="connect">{escape(text["confirm"])}</button>
<button class="ds-btn" type="submit" name="action" value="cancel">{escape(text["cancel"])}</button>
</div>
</form>"""
    return page(lang, text["code_title"], body, status, pending.redirect_origin, secure)
