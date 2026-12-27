"""The OpenID Connect protocol: discovery, the authorization code flow with PKCE and the
check of the ID token. No database and no pages here."""
import base64
import hashlib
import hmac
import secrets
from urllib.parse import quote_plus, urlencode, urlsplit

import jwt
import requests
from urllib3.exceptions import HTTPError as Urllib3Error

from backend.features.notifications import targets

TIMEOUT = 10
MAX_BYTES = 1024 * 1024
# Only signatures made with the provider's private key. Never "none", and never HS*: with
# those the token would be checked with a secret instead of the provider's public key.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512",
              "ES256", "ES384", "ES512", "EdDSA")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class SsoError(Exception):
    """Something is wrong with the provider or its answer. The message is for people and
    never holds a secret, a code or a token."""


def check_address(url, what="The provider address"):
    """https only (plain http just for this computer, for testing). On a server that may
    only call public addresses (NOTIFICATION_TARGETS=public) that rule holds here too."""
    try:
        parts = urlsplit(url or "")
        parts.port  # raises on a bad port
    except ValueError:
        raise SsoError(f"{what} cannot be read.")
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in LOCAL_HOSTS):
        raise SsoError(f"{what} must start with https://")
    try:
        targets.check_url(url)
    except targets.TargetRefused as exc:
        raise SsoError(str(exc))


def _request(method, url, **kwargs):
    session = targets.http_session() if targets.public_only() else requests.Session()
    try:
        with session:
            response = session.request(method, url, timeout=TIMEOUT, allow_redirects=False,
                                       stream=True, **kwargs)
            body = response.raw.read(MAX_BYTES + 1, decode_content=True)
    except targets.TargetRefused as exc:
        raise SsoError(str(exc))
    except requests.exceptions.SSLError:
        raise SsoError("The provider's HTTPS certificate is not trusted by this server.")
    except (requests.RequestException, Urllib3Error, OSError):
        raise SsoError("The provider could not be reached.")
    if len(body) > MAX_BYTES:
        raise SsoError("The provider's answer is too large.")
    if response.status_code != 200:
        raise SsoError(f"The provider answered with error {response.status_code}.")
    response._content = body
    try:
        data = response.json()
    except ValueError:
        raise SsoError("The provider's answer cannot be read.")
    if not isinstance(data, dict):
        raise SsoError("The provider's answer cannot be read.")
    return data


def discover(issuer):
    """The provider's own description of itself."""
    check_address(issuer)
    doc = _request("GET", issuer.rstrip("/") + "/.well-known/openid-configuration")
    found = doc.get("issuer")
    if not isinstance(found, str) or found.rstrip("/") != issuer.rstrip("/"):
        raise SsoError("The provider names another address than the one entered. Use exactly "
                       "the address the provider shows as its issuer.")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not isinstance(doc.get(key), str):
            raise SsoError("This address does not describe an OpenID Connect provider.")
        check_address(doc[key], "An address the provider gave")
    return doc


def new_flow():
    """The one-time values of one sign-in."""
    return {"state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24),
            "verifier": secrets.token_urlsafe(48)}


def authorization_url(doc, client_id, redirect_uri, flow):
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(flow["verifier"].encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    query = urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
        "scope": "openid profile", "state": flow["state"], "nonce": flow["nonce"],
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    endpoint = doc["authorization_endpoint"]
    return endpoint + ("&" if "?" in endpoint else "?") + query


def exchange(doc, client_id, client_secret, code, redirect_uri, verifier):
    """Trade the code for tokens, directly between this server and the provider."""
    data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
            "code_verifier": verifier}
    methods = doc.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]
    auth = None
    if "client_secret_basic" in methods:
        auth = (quote_plus(client_id), quote_plus(client_secret))
    else:
        data.update(client_id=client_id, client_secret=client_secret)
    return _request("POST", doc["token_endpoint"], data=data, auth=auth,
                    headers={"Accept": "application/json"})


def _signing_key(doc, header):
    keys = _request("GET", doc["jwks_uri"]).get("keys")
    keys = [k for k in keys if isinstance(k, dict) and k.get("use", "sig") == "sig"] \
        if isinstance(keys, list) else []
    kid = header.get("kid")
    if kid is not None:
        keys = [k for k in keys if k.get("kid") == kid]
    if len(keys) != 1:
        raise SsoError("The provider's signing key was not found.")
    return jwt.PyJWK(keys[0], algorithm=header["alg"])


def verify_id_token(doc, client_id, token, nonce):
    """The claims of an ID token that is signed by the provider, meant for this app, still
    valid and made for this very sign-in."""
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") not in ALGORITHMS:
            raise SsoError("The provider signs with a method PrivateGlue does not accept.")
        claims = jwt.decode(token, _signing_key(doc, header), algorithms=[header["alg"]],
                            audience=client_id, issuer=doc["issuer"], leeway=60,
                            options={"require": ["iss", "sub", "aud", "exp", "iat"]})
    except jwt.ImmatureSignatureError:
        raise SsoError("The clocks of this server and the provider do not agree.")
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise SsoError("The provider's answer did not pass the security check.")
    given = claims.get("nonce")
    if not isinstance(given, str) or not hmac.compare_digest(given.encode(), nonce.encode()):
        raise SsoError("The provider's answer does not belong to this sign-in.")
    audience = claims.get("aud")
    azp = claims.get("azp")
    if (azp is not None and azp != client_id) or (
            isinstance(audience, list) and len(audience) > 1 and azp != client_id):
        raise SsoError("The provider's answer is meant for another application.")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not 0 < len(subject) <= 255:
        raise SsoError("The provider's answer names nobody.")
    return claims


def preferred_username(doc, tokens, claims):
    """The user name at the provider, from the ID token or else the userinfo address."""
    name = claims.get("preferred_username")
    endpoint, access = doc.get("userinfo_endpoint"), tokens.get("access_token")
    if not name and isinstance(endpoint, str) and isinstance(access, str):
        check_address(endpoint, "An address the provider gave")
        info = _request("GET", endpoint, headers={"Authorization": "Bearer " + access})
        if info.get("sub") == claims["sub"]:
            name = info.get("preferred_username")
    return name.strip()[:64] if isinstance(name, str) else ""
