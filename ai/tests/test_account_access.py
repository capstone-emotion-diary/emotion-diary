import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from conversation.config import ConversationSettings
from main import create_app
from privacy_memory.api import MemorySettings


@pytest.fixture
def identity(tmp_path):
    keys = {
        kid: rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for kid in ("first", "next")
    }
    published = ["first"]

    class Keys(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            public = [
                dict(
                    jwt.algorithms.RSAAlgorithm.to_jwk(
                        keys[kid].public_key(), as_dict=True
                    ),
                    kid=kid,
                    use="sig",
                    alg="RS256",
                )
                for kid in published
            ]
            data = json.dumps({"keys": public}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Keys)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = ConversationSettings(
        auth_jwks_url=f"http://127.0.0.1:{server.server_port}/keys",
        database=str(tmp_path / "accounts.sqlite3"),
        server_token="synthetic-legacy-token",
        provider="bedrock",
        bedrock_region="ap-northeast-2",
        model_name="mock",
    )

    def bearer(subject="account_" + "1" * 32, *, kid="first", headers=None, **changes):
        now = int(time.time())
        claims = {
            "iss": settings.auth_issuer,
            "aud": settings.auth_audience,
            "sub": subject,
            "exp": now + 600,
            "iat": now,
            "scope": "diary",
            **changes,
        }
        token = jwt.encode(
            claims,
            keys[kid],
            algorithm="RS256",
            headers={"typ": "at+jwt", "kid": kid, **(headers or {})},
        )
        return {"Authorization": "Bearer " + token}

    try:
        with TestClient(
            create_app(MemorySettings(token="separate-memory-token"), settings)
        ) as client:
            yield client, bearer, published
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_key_rotation_and_claims(identity):
    client, bearer, published = identity

    def create(header):
        return client.post(
            "/v1/conversations", headers=header, json={"request_id": "same"}
        )

    assert create(bearer()).status_code == 200
    published.append("next")
    # JWKS clients throttle unknown-kid refreshes; a staged key is visible
    # at the next periodic refresh without restarting the application.
    with patch("jwt.jwks_client.time.monotonic", return_value=time.monotonic() + 62):
        assert create(bearer(kid="next")).status_code == 200
    for header in (
        {},
        bearer(iss="another-issuer"),
        bearer(aud="other-api"),
        bearer(exp=1),
        bearer(nbf=int(time.time()) + 60),
        bearer(subject="demo"),
        bearer(headers={"kid": "unknown"}),
        bearer(headers={"typ": "refresh+jwt"}),
        {"Authorization": "Bearer edr_synthetic-refresh-token"},
    ):
        assert create(header).status_code == 401
    assert create(bearer(scope="profile")).status_code == 403
    assert client.post("/v1/memory", headers=bearer(), json={}).status_code == 401


def test_server_scope_partitions_sessions_registries_and_streams(identity):
    client, bearer, _ = identity
    first, second, demo = (
        bearer(),
        bearer("account_" + "2" * 32),
        {"Authorization": "Bearer synthetic-legacy-token"},
    )
    # Identical registry and request IDs belong to each authenticated principal.
    body = {"request_id": "same", "registry_id": "same-registry"}
    sessions = [
        client.post("/v1/conversations", headers=h, json=body).json()["session_id"]
        for h in (first, second, demo)
    ]
    assert len(set(sessions)) == 3
    path = "/v1/conversations/" + sessions[0]
    assert client.get(path, headers=first).status_code == 200
    for header in (second, demo):
        for action in ("", "/diary-draft"):
            assert client.get(path + action, headers=header).status_code == 404
        assert client.delete(path + "/memory", headers=header).status_code == 404
        stream = client.post(path + "/turns/stream", headers=header, json={})
        assert stream.status_code == 404
        assert "event-stream" not in stream.headers["content-type"]
        assert (
            client.get(path, headers=header).json()
            == client.get("/v1/conversations/nonexistent", headers=header).json()
        )
