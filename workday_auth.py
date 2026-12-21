"""Sign in to Workday as a person, for the Caller agent's Delegate skill (OAuth 2.0 authorization code with PKCE).

The first run prints a sign-in link. Open it, sign in to Workday as the person the game should act as, and press
Allow. The browser then goes to https://localhost:8765/callback?code=... and shows an error page: that is expected,
nothing listens there. Copy the whole address from the address bar and paste it into the terminal.

The token is kept in ~/.config/minecraft-workday-a2a/token.json (readable by you only) and refreshed when Workday
gives a refresh token. Nothing secret is ever printed.

    python3 workday_auth.py          # sign in once and save the token
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("MWA_CONFIG", HERE / "config.json"))
TOKEN_FILE = Path.home() / ".config" / "minecraft-workday-a2a" / "token.json"


def load_config() -> dict:
    """config.json (copy config.example.json). The client secret may come from WORKDAY_CLIENT_SECRET instead."""
    if not CONFIG.exists():
        raise SystemExit(f"No {CONFIG.name}: copy config.example.json to config.json and fill it in.")
    cfg = json.loads(CONFIG.read_text())
    cfg["agent_host"] = cfg["agent_host"].rstrip("/")
    cfg["client_secret"] = os.environ.get("WORKDAY_CLIENT_SECRET") or cfg.get("client_secret", "")
    return cfg


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def token_url(cfg: dict) -> str:
    return f"{cfg['agent_host']}/auth/oauth2/{cfg['tenant']}/token"


def _post_token(cfg: dict, fields: dict) -> dict:
    fields = {**fields, "client_id": cfg["client_id"]}
    if cfg["client_secret"]:
        fields["client_secret"] = cfg["client_secret"]
    req = urllib.request.Request(token_url(cfg), data=urllib.parse.urlencode(fields).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            tok = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Workday refused the token request: HTTP {e.code} {e.read().decode(errors='replace')[:300]}")
    tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 60
    return tok


def _save(tok: dict) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # readable by you only, from the start
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(tok))
    TOKEN_FILE.chmod(0o600)


def sign_in(cfg: dict) -> dict:
    """The one-time browser sign-in: the person signs in and presses Allow, then pastes the address back."""
    verifier = _b64(secrets.token_bytes(48))
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    state = _b64(secrets.token_bytes(12))
    url = f"{cfg['agent_host']}/auth/authorize/{cfg['tenant']}?" + urllib.parse.urlencode({
        "client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"], "response_type": "code",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    print("Open this link, sign in to Workday and press Allow:\n\n" + url + "\n")
    webbrowser.open(url)
    pasted = input("Then paste the address the browser ended on (it starts with "
                   f"{cfg['redirect_uri']}):\n> ").strip()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(pasted).query)
    if q.get("state", [""])[0] != state:
        raise SystemExit("That address is from another sign-in. Run again and paste the newest one.")
    if "code" not in q:
        raise SystemExit(f"No code in that address: {q.get('error', ['unknown'])[0]}")
    tok = _post_token(cfg, {"grant_type": "authorization_code", "code": q["code"][0],
                            "redirect_uri": cfg["redirect_uri"], "code_verifier": verifier})
    _save(tok)
    return tok


def access_token(cfg: dict, interactive: bool = True) -> str:
    """A valid access token: the saved one, a refreshed one, or a new sign-in."""
    tok = json.loads(TOKEN_FILE.read_text()) if TOKEN_FILE.exists() else {}
    if tok.get("access_token") and tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    if tok.get("refresh_token"):
        try:
            new = _post_token(cfg, {"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]})
            new.setdefault("refresh_token", tok["refresh_token"])
            _save(new)
            return new["access_token"]
        except SystemExit as e:
            print(f"Refresh failed, signing in again. ({e})", file=sys.stderr)
    if not interactive:
        raise SystemExit("The Workday sign-in has run out: run python3 workday_auth.py")
    return sign_in(cfg)["access_token"]


def forget() -> None:
    """Drop the saved token, so the next call signs in again."""
    TOKEN_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    c = load_config()
    forget()
    t = sign_in(c)
    print(f"Signed in. Token saved to {TOKEN_FILE} (expires in {t.get('expires_in', '?')} s,"
          f" refresh token: {'yes' if t.get('refresh_token') else 'no'}).")
