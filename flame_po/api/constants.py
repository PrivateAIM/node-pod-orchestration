"""Shared auth objects for the API.

Every protected route is verified against the global Authup instance's JWKS
(``AUTHUP_JWKS_URL``).

Module-level objects used by :mod:`flame_po.api.oauth`:

* :data:`AUTHUP_CLIENT`: cached :class:`_ProxiedPyJWKClient` for Authup's
  JWKS, or ``None`` if ``AUTHUP_JWKS_URL`` is unset or empty.
* :data:`AUTHUP_SCHEME`: ``HTTPBearer`` yielding
  ``HTTPAuthorizationCredentials``.
"""

import os
from typing import Any

from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError
from httpx2 import HTTPError
from fastapi.security import HTTPBearer

from flame_po.utils.hub_client import init_proxied_http_client


class _ProxiedPyJWKClient(PyJWKClient):
    """PyJWKClient that fetches the JWK set through the node's Hub proxy/CA settings.

    The global Authup instance lives next to the Hub, so it is only reachable
    the way the Hub client reaches it (``PO_HTTP(S)_PROXY`` mounts and
    ``EXTRA_CA_CERTS``); PyJWKClient's default urllib fetch honours neither.
    """

    def fetch_data(self) -> Any:
        try:
            with init_proxied_http_client(timeout=self.timeout) as http_client:
                response = http_client.get(self.uri, headers=self.headers)
                response.raise_for_status()
                jwk_set = response.json()
        except (HTTPError, ValueError) as e:
            raise PyJWKClientConnectionError(
                f'Fail to fetch data from the url, err: "{e}"'
            ) from e
        # Same cache contract as PyJWKClient.fetch_data: only cache successes.
        if self.jwk_set_cache is not None:
            self.jwk_set_cache.put(jwk_set)
        return jwk_set


_AUTHUP_JWKS_URL = os.getenv("AUTHUP_JWKS_URL")
# Created once so PyJWKClient's JWK-set cache and kid LRU persist across
# requests, instead of fetching Authup's JWKS on every call.
AUTHUP_CLIENT = _ProxiedPyJWKClient(_AUTHUP_JWKS_URL) if _AUTHUP_JWKS_URL else None
AUTHUP_SCHEME = HTTPBearer()  # Extracts the raw bearer token from the Authorization header

