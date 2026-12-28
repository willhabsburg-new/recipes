"""The server side of "Sign in with Google" (OpenID Connect, authorization code flow)."""

import base64
import hashlib
import json
import logging
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode

from ..config import Settings

log = logging.getLogger(__name__)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class GoogleError(Exception):
    pass


def redirect_uri(settings: Settings) -> str:
    return f"{settings.public_url}/api/auth/google/callback"


def auth_url(settings: Settings, state: str, nonce: str, verifier: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.google_client_id,
        "redirect_uri": redirect_uri(settings),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })


def _post(url: str, fields: dict) -> dict:
    try:
        with urllib.request.urlopen(url, urlencode(fields).encode(), timeout=15) as response:
            return json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.warning("Google sign-in failed: %s", e)
        raise GoogleError("Google didn't answer") from None


def claims(settings: Settings, code: str, verifier: str, nonce: str) -> dict:
    """Swap the code for the account's details.

    The ID token's signature isn't checked: it comes straight from Google over HTTPS in
    exchange for our client secret, which Google documents as enough. Never use this on a token
    that arrived any other way."""
    reply = _post(TOKEN_URL, {
        "code": code,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "redirect_uri": redirect_uri(settings),
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    })
    try:
        payload = reply["id_token"].split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        ok = (data["iss"] in ISSUERS and data["aud"] == settings.google_client_id
              and data["exp"] > time.time() and data["nonce"] == nonce and data["sub"])
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        ok = False
    if not ok or data.get("email_verified") not in (True, "true") or not data.get("email"):
        raise GoogleError("Google's answer didn't check out")
    return data


def owns_address(data: dict) -> bool:
    """Whether Google runs this mailbox, rather than having only checked it once."""
    return data["email"].lower().endswith("@gmail.com") or bool(data.get("hd"))
