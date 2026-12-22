"""mitmproxy addon: inject a JWT bearer token into every forwarded request.

Mirrors restgym/apis/blog/auth.py (ported to httpx, which ships in the
ghcr.io/restberus/mitmproxy image). Runs in the auth-proxy sidecar, so the
blog app is reachable on localhost.

Token handling is deliberately robust:
- The token is fetched **eagerly at proxy startup** (`running`) with retries,
  so it is ready before any tool traffic arrives. A high-throughput tool that
  floods the proxy immediately (e.g. morest) would otherwise race the lazy
  first-request fetch - its own signin call competes with the flood, fails,
  and every request gets forwarded without a token (HTTP 401).
- Acquisition is guarded by a lock so concurrent requests don't stampede.
- If no token is available, requests are still forwarded (fail open) - without
  the header - so the tool keeps exercising the API rather than stalling.
"""

import threading
import time

import httpx
from mitmproxy import http

BASE_URL = "http://localhost:8080"
MAX_STARTUP_WAIT_SECONDS = 120


class Authenticate:
    def __init__(self):
        self.token = None
        self._lock = threading.Lock()

    def _fetch_token(self) -> str:
        signup_payload = {
            "firstName": "userFirstName",
            "lastName": "userLastName",
            "username": "userUsername",
            "password": "userPassword",
            "email": "user@gmail.com",
        }
        signin_payload = {
            "usernameOrEmail": "userUsername",
            "password": "userPassword",
        }
        with httpx.Client(base_url=BASE_URL, timeout=10) as client:
            # Signup may fail if the user already exists (e.g. after a restart);
            # that's fine - we only need signin to succeed.
            try:
                client.post("/api/auth/signup", json=signup_payload)
            except httpx.HTTPError as e:
                print(f"[auth] signup failed (ignored): {e}")
            signin_response = client.post("/api/auth/signin", json=signin_payload)
            signin_response.raise_for_status()
            return str(signin_response.json()["accessToken"])

    def _ensure_token(self, deadline: float | None = None) -> str | None:
        if self.token is not None:
            return self.token
        with self._lock:
            if self.token is not None:
                return self.token
            attempt = 0
            while deadline is None or time.monotonic() < deadline:
                try:
                    self.token = self._fetch_token()
                    print(f"[auth] token acquired after {attempt + 1} attempt(s)")
                    return self.token
                except Exception as e:
                    attempt += 1
                    backoff = min(2**attempt, 10)
                    print(f"[auth] token fetch failed (attempt {attempt}): {e}; retry in {backoff}s")
                    time.sleep(backoff)
            return self.token

    def running(self):
        """Acquire the token before serving traffic (best effort, time-bounded)."""
        self._ensure_token(deadline=time.monotonic() + MAX_STARTUP_WAIT_SECONDS)

    def request(self, flow: http.HTTPFlow):
        token = self.token or self._ensure_token(deadline=time.monotonic() + 10)
        if token:
            flow.request.headers["Authorization"] = "Bearer " + token
        # else: fail open - forward unmodified so the tool keeps making progress.


addons = [Authenticate()]
