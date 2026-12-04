"""Tests for flame_po/api/oauth.py and the auth objects in flame_po/api/constants.py.

conftest sets AUTHUP_JWKS_URL before flame_po/api/constants.py is imported, so
AUTHUP_CLIENT is the module-level _ProxiedPyJWKClient. Import-time construction
of the auth objects is tested in fresh interpreters (subprocess).
"""

import json
import os
import subprocess
import sys

import pytest
from unittest.mock import MagicMock, patch
from fastapi import HTTPException


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _credentials(token="valid.jwt.token"):
    from fastapi.security import HTTPAuthorizationCredentials
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def _run_isolated(code, **env_overrides):
    """Run ``code`` in a fresh interpreter with a controlled auth env; return its last stdout line as JSON."""
    env = {k: v for k, v in os.environ.items() if k != "AUTHUP_JWKS_URL"}
    env.update(env_overrides)
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


# ─── valid_analysis_token (Authup) ────────────────────────────────────────────

class TestValidAnalysisToken:
    def test_client_token_returns_decoded_payload(self):
        from flame_po.api.oauth import valid_analysis_token

        payload = {"sub": "analysis-client", "sub_kind": "client", "exp": 1}
        mock_jwks_client = MagicMock()
        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", mock_jwks_client),
            patch("flame_po.api.oauth.decode", return_value=payload) as mock_decode,
        ):
            assert valid_analysis_token(_credentials()) == payload

        mock_jwks_client.get_signing_key_from_jwt.assert_called_once_with("valid.jwt.token")
        assert mock_decode.call_args.args[0] == "valid.jwt.token"
        options = mock_decode.call_args.kwargs["options"]
        assert options["require"] == ["exp"]
        assert options["verify_signature"] is True
        assert options["verify_exp"] is True
        assert options["verify_aud"] is False

    def test_user_token_raises_401(self):
        from flame_po.api.oauth import valid_analysis_token

        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", MagicMock()),
            patch("flame_po.api.oauth.decode", return_value={"sub": "u", "sub_kind": "user", "exp": 1}),
        ):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials())

        assert exc_info.value.status_code == 401
        assert "Not authenticated" in exc_info.value.detail

    def test_token_without_sub_kind_raises_401(self):
        from flame_po.api.oauth import valid_analysis_token

        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", MagicMock()),
            patch("flame_po.api.oauth.decode", return_value={"sub": "x", "exp": 1}),
        ):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials())

        assert exc_info.value.status_code == 401

    def test_invalid_token_raises_401(self):
        import jwt as jwt_lib
        from flame_po.api.oauth import valid_analysis_token

        mock_jwks_client = MagicMock()
        mock_jwks_client.get_signing_key_from_jwt.side_effect = jwt_lib.exceptions.InvalidTokenError("bad token")

        with patch("flame_po.api.oauth.AUTHUP_CLIENT", mock_jwks_client):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials("bad.token.here"))

        assert exc_info.value.status_code == 401
        assert "Not authenticated" in exc_info.value.detail

    def test_missing_exp_claim_raises_401(self):
        import jwt as jwt_lib
        from flame_po.api.oauth import valid_analysis_token

        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", MagicMock()),
            patch("flame_po.api.oauth.decode", side_effect=jwt_lib.exceptions.MissingRequiredClaimError("exp")),
        ):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials())

        assert exc_info.value.status_code == 401

    def test_unknown_kid_raises_401(self):
        import jwt as jwt_lib
        from flame_po.api.oauth import valid_analysis_token

        mock_jwks_client = MagicMock()
        mock_jwks_client.get_signing_key_from_jwt.side_effect = (
            jwt_lib.exceptions.PyJWKClientError('Unable to find a signing key that matches: "x"')
        )
        with patch("flame_po.api.oauth.AUTHUP_CLIENT", mock_jwks_client):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials())

        assert exc_info.value.status_code == 401
        assert "Not authenticated" in exc_info.value.detail

    def test_jwks_connection_error_raises_503(self):
        import jwt as jwt_lib
        from flame_po.api.oauth import valid_analysis_token

        mock_jwks_client = MagicMock()
        mock_jwks_client.get_signing_key_from_jwt.side_effect = (
            jwt_lib.exceptions.PyJWKClientConnectionError("down")
        )
        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", mock_jwks_client),
            patch("flame_po.api.oauth.logger") as mock_logger,
        ):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials())

        assert exc_info.value.status_code == 503
        assert exc_info.value.detail == "AUTHUP JWKS unavailable"
        mock_logger.error.assert_called_once()

    def test_unconfigured_jwks_url_raises_500(self):
        from flame_po.api.oauth import valid_analysis_token

        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", None),
            patch("flame_po.api.oauth.logger") as mock_logger,
        ):
            with pytest.raises(HTTPException) as exc_info:
                valid_analysis_token(_credentials())

        assert exc_info.value.status_code == 500
        assert exc_info.value.detail == "AUTHUP_JWKS_URL is not configured"
        mock_logger.error.assert_called_once()

    def test_jwks_client_is_reused_across_calls(self):
        from flame_po.api.oauth import valid_analysis_token

        mock_jwks_client = MagicMock()
        with (
            patch("flame_po.api.oauth.AUTHUP_CLIENT", mock_jwks_client),
            patch("flame_po.api.constants._ProxiedPyJWKClient") as mock_ctor,
            patch("flame_po.api.oauth.decode", return_value={"sub": "x", "sub_kind": "client"}),
        ):
            valid_analysis_token(_credentials())
            valid_analysis_token(_credentials())

        mock_ctor.assert_not_called()
        assert mock_jwks_client.get_signing_key_from_jwt.call_count == 2


# ─── Dependency / route wiring ────────────────────────────────────────────────

_PROTECTED_PATHS = {
    "/po/", "/po/history", "/po/history/{analysis_id}", "/po/logs", "/po/logs/{analysis_id}",
    "/po/status", "/po/status/{analysis_id}", "/po/pods", "/po/pods/{analysis_id}",
    "/po/stop", "/po/stop/{analysis_id}", "/po/delete", "/po/delete/{analysis_id}",
    "/po/cleanup/{cleanup_type}", "/po/stream_logs",
}


def route_auth(app):
    """Map each protected /po path to the security schemes its operations require.

    Read from the generated OpenAPI spec, so it is independent of FastAPI's
    internal route structure: ``HTTPBearer`` means valid_analysis_token
    (Authup).
    """
    out = {}
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/po") or path == "/po/healthz":
            continue
        out[path] = sorted({name for op in ops.values() for req in op.get("security", []) for name in req})
    return out


class TestDependencyWiring:
    def test_analysis_token_is_resolved_via_bearer_scheme(self):
        """The token must come from the Authorization header, never from query or body."""
        from fastapi.dependencies.utils import get_dependant
        from flame_po.api.constants import AUTHUP_SCHEME
        from flame_po.api.oauth import valid_analysis_token

        dependant = get_dependant(path="/x", call=valid_analysis_token)

        assert not dependant.body_params
        assert not dependant.query_params
        assert [d.call for d in dependant.dependencies] == [AUTHUP_SCHEME]

    def test_analysis_token_is_wired_on_every_route(self, api_test_client):
        wiring = route_auth(api_test_client.app)

        assert set(wiring) == _PROTECTED_PATHS
        assert all(schemes == ["HTTPBearer"] for schemes in wiring.values()), wiring


# ─── Auth objects (flame_po/api/constants.py) ──────────────────────────────────────

class TestAuthObjects:
    """constants.py builds the auth objects at import time, so each case runs in a fresh interpreter."""

    _PROBE = (
        "import json; from flame_po.api import constants as c; print(json.dumps({"
        "'authup_client': type(c.AUTHUP_CLIENT).__name__, "
        "'authup_scheme': type(c.AUTHUP_SCHEME).__name__}))"
    )

    def test_authup_client_built_from_jwks_url(self):
        r = _run_isolated(self._PROBE, AUTHUP_JWKS_URL="http://authup.test/jwks")
        assert r == {"authup_client": "_ProxiedPyJWKClient", "authup_scheme": "HTTPBearer"}

    def test_no_authup_client_without_jwks_url(self):
        r = _run_isolated(self._PROBE, AUTHUP_JWKS_URL="")
        assert r["authup_client"] == "NoneType"


# ─── _ProxiedPyJWKClient ──────────────────────────────────────────────────────

class TestProxiedPyJWKClient:
    _JWKS = {"keys": [{"kty": "oct", "k": "c2VjcmV0", "alg": "HS256", "kid": "k1"}]}

    @staticmethod
    def _ctor(response=None, side_effect=None):
        http_client = MagicMock()
        http_client.__enter__.return_value = http_client
        if side_effect is not None:
            http_client.get.side_effect = side_effect
        else:
            http_client.get.return_value = response
        return MagicMock(return_value=http_client), http_client

    def test_fetches_jwks_through_proxied_client_and_caches(self):
        from flame_po.api.constants import _ProxiedPyJWKClient

        response = MagicMock()
        response.json.return_value = self._JWKS
        ctor, http_client = self._ctor(response)
        client = _ProxiedPyJWKClient("https://authup.test/realms/master/jwks")

        with patch("flame_po.api.constants.init_proxied_http_client", ctor):
            assert client.fetch_data() == self._JWKS

        ctor.assert_called_once_with(timeout=client.timeout)
        assert http_client.get.call_args.args[0] == "https://authup.test/realms/master/jwks"
        # The cache stores the parsed key set (PyJWT rejects empty key sets here).
        assert [k.key_id for k in client.jwk_set_cache.get().keys] == ["k1"]

    def test_http_error_raises_connection_error(self):
        import httpx2
        from jwt.exceptions import PyJWKClientConnectionError
        from flame_po.api.constants import _ProxiedPyJWKClient

        ctor, _ = self._ctor(side_effect=httpx2.ConnectError("refused"))
        client = _ProxiedPyJWKClient("https://authup.test/realms/master/jwks")

        with patch("flame_po.api.constants.init_proxied_http_client", ctor):
            with pytest.raises(PyJWKClientConnectionError):
                client.fetch_data()
