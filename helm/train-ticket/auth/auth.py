"""mitmproxy addon: inject a self-minted train-ticket JWT into every request.

Train-ticket validates JWTs with a hardcoded HS256 secret ("secret", see
ts-common/.../JWTUtil.java) and only checks signature + expiry. The login
endpoint lives on ts-auth-service, which is frequently NOT co-deployed with the
chart under test, so instead of logging in we mint a valid token locally with
pyjwt (present in the ghcr.io/restberus/mitmproxy image). This mirrors the
project's own JWTGenerator.generateJwtTokenAdmin (ts-common): same subject and
id as the seeded admin (see ts-auth-service InitUser), so captured traffic maps
to a real user. We additionally carry ROLE_USER alongside ROLE_ADMIN so that
endpoints gated on either role are reachable. The token is refreshed shortly
before it expires so long runs stay authenticated.

Note on the key: ts-auth-service signs with `Base64("secret")` passed to jjwt's
String overload, which base64-DECODES it back to the bytes b"secret" before the
HMAC. So the effective signing key is b"secret" -> pyjwt key "secret" matches.
"""

import time

import jwt
from mitmproxy import http

SECRET = "secret"
ALGORITHM = "HS256"
# Seeded admin from ts-auth-service InitUser (username "admin"); the user "id"
# claim is the fixed UUID used by JWTGenerator.generateJwtTokenAdmin.
USERNAME = "admin"
USER_ID = "00000000-0000-0000-0000-000000000000"
ROLES = ["ROLE_USER", "ROLE_ADMIN"]
TTL_SECONDS = 3600
REFRESH_MARGIN = 300


class Authenticate:
    def __init__(self):
        self._token: str | None = None
        self._exp: float = 0.0

    def _get(self) -> str | None:
        now = time.time()
        if self._token is None or now > self._exp - REFRESH_MARGIN:
            self._exp = int(now) + TTL_SECONDS
            self._token = jwt.encode(
                {
                    "sub": USERNAME,
                    "roles": ROLES,
                    "id": USER_ID,
                    "iat": int(now),
                    "exp": self._exp,
                },
                SECRET,
                algorithm=ALGORITHM,
            )
        return self._token

    def request(self, flow: http.HTTPFlow):
        if flow.request.headers.get("Authorization") is None:
            token = self._get()
            if token:
                flow.request.headers["Authorization"] = "Bearer " + token


addons = [Authenticate()]
