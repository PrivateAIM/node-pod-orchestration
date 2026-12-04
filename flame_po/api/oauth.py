"""Bearer token validation for the Pod Orchestration API.

:func:`valid_analysis_token` verifies bearer tokens against the global Authup
instance's JWKS and only accepts Authup *client* tokens
(``sub_kind == "client"``). :mod:`flame_po.api.api` wires it on every protected
route.
"""

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from jwt import decode
from jwt.exceptions import InvalidTokenError, PyJWKClientError, PyJWKClientConnectionError
from typing import Annotated

from flame_po.api.constants import AUTHUP_CLIENT, AUTHUP_SCHEME
from flame_po.utils.po_logging import get_logger


logger = get_logger()


def valid_analysis_token(auth_creds: Annotated[HTTPAuthorizationCredentials, Depends(AUTHUP_SCHEME)]) -> dict:
    """FastAPI dependency that validates an Authup client bearer token.

    The token is checked against Authup's signing keys via the cached
    :data:`~flame_po.api.constants.AUTHUP_CLIENT`; signature and expiration are
    verified (``exp`` is required), audience validation is intentionally
    disabled. The token must be an Authup *client* token
    (``sub_kind == "client"``), as minted via the client_credentials grant, e.g.
    the ``AUTHUP_TOKEN`` of an analysis or a token of the node's Hub client;
    Authup user tokens are rejected.

    Args:
        auth_creds: The bearer credentials extracted by
            :data:`~flame_po.api.constants.AUTHUP_SCHEME`.

    Returns:
        The decoded JWT claims as a dictionary.

    Raises:
        HTTPException: 401 if the token is malformed, invalid, expired, lacks
            ``exp``, cannot be matched to/verified against Authup's signing keys
            or is not a client token; 503 if Authup's JWKS cannot be fetched; 500
            if ``AUTHUP_JWKS_URL`` is not configured.
    """
    if AUTHUP_CLIENT is None:
        logger.error(f"AUTHUP_JWKS_URL is not configured")
        raise HTTPException(status_code=500, detail="AUTHUP_JWKS_URL is not configured")
    try:
        credentials = auth_creds.credentials
        sig_key = AUTHUP_CLIENT.get_signing_key_from_jwt(credentials)
        claims = decode(
            credentials,
            key=sig_key,
            options={
                "verify_signature": True,
                "verify_aud": False,
                "verify_exp": True,
                "require": ["exp"],
            },
        )
        if claims.get("sub_kind") != "client":
            raise HTTPException(status_code=401, detail="Not authenticated")
        return claims
    except PyJWKClientConnectionError as e:
        logger.error(f"Failed to fetch AUTHUP JWKS: {repr(e)}")
        raise HTTPException(status_code=503, detail="AUTHUP JWKS unavailable") from e
    except PyJWKClientError:
        # e.g. no signing key matches the token's kid
        raise HTTPException(status_code=401, detail="Not authenticated") from None
    except InvalidTokenError:
        raise HTTPException(status_code=401, detail="Not authenticated") from None
