"""mitmproxy addon: inject a JSESSIONID cookie into every forwarded request.

Mirrors restgym/apis/market/auth.py (ported to httpx, which ships in the
ghcr.io/restberus/mitmproxy image). Runs in the auth-proxy sidecar, so the
market app is reachable on localhost.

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
MAX_STARTUP_WAIT_SECONDS = 30


class Authenticate:
    def __init__(self):
        self.token = None
        self._lock = threading.Lock()

    def _fetch_token(self) -> str:
        signup_payload = {
            "email": "anothertestuser@gmail.com",
            "password": "testing",
            "phone": "+39 3406089282",
            "address": "address",
            "name": "test",
        }
        with httpx.Client(base_url=BASE_URL, timeout=10) as client:
            # Signup may fail if the user already exists; that's fine.
            # We just need the JSESSIONID cookie from the response.
            try:
                response = client.post("/register", json=signup_payload)
            except httpx.HTTPError as e:
                print(f"[auth] signup request failed: {e}")
                raise

            token = response.cookies.get("JSESSIONID")
            if not token:
                print(f"[auth] signup succeeded but JSESSIONID cookie missing. Status: {response.status_code}")
                raise RuntimeError("JSESSIONID cookie not found in signup response")

            return str(token)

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
            flow.request.headers["Cookie"] = f"JSESSIONID={token}"


addons = [Authenticate()]
