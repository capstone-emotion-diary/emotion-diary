"""Verify short-lived Spring access tokens against the configured public key set."""

import re

import jwt
from jwt import PyJWKClient

from privmask.protocol import PrivacyError


class AccountTokens:
    def __init__(self, settings):
        self.settings = settings
        self.keys = PyJWKClient(settings.auth_jwks_url, timeout=3, lifespan=60)

    def scope(self, header):
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 8192:
            raise PrivacyError("unauthorized")
        try:
            metadata = jwt.get_unverified_header(token)
            if (
                metadata.get("alg") != "RS256"
                or metadata.get("typ") != "at+jwt"
                or not isinstance(metadata.get("kid"), str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", metadata["kid"])
                or any(k in metadata for k in ("jku", "jwk", "x5u", "crit"))
            ):
                raise PrivacyError("unauthorized")
            signing_key = self.keys.get_signing_key(metadata["kid"])
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self.settings.auth_issuer,
                audience=self.settings.auth_audience,
                options={"require": ["iss", "aud", "exp", "sub", "iat"]},
            )
        except jwt.PyJWKClientConnectionError:
            raise PrivacyError("auth_unavailable") from None
        except (jwt.PyJWTError, ValueError, TypeError):
            raise PrivacyError("unauthorized") from None
        if not re.fullmatch(r"account_[0-9a-f]{32}", claims["sub"]):
            raise PrivacyError("unauthorized")
        if (
            not isinstance(claims.get("scope"), str)
            or "diary" not in claims["scope"].split()
        ):
            raise PrivacyError("forbidden")
        return claims["sub"]
