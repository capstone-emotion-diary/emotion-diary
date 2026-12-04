package com.capstone.emotiondiary.auth;

import com.nimbusds.jose.JOSEException;
import com.nimbusds.jose.JOSEObjectType;
import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.JWSHeader;
import com.nimbusds.jose.crypto.RSASSASigner;
import com.nimbusds.jose.crypto.RSASSAVerifier;
import com.nimbusds.jose.jwk.KeyUse;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import com.nimbusds.jwt.JWTClaimsSet;
import com.nimbusds.jwt.SignedJWT;
import java.text.ParseException;
import java.time.Instant;
import java.util.Arrays;
import java.util.Date;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

@Component
class AccountTokens {
  static final long ACCESS_SECONDS = 600;
  private final JdbcTemplate db;
  private final String issuer;
  private final String audience;
  private final String activeKid;
  private final Set<String> published;

  AccountTokens(
      JdbcTemplate db,
      @Value("${AUTH_ISSUER:emotion-diary-accounts}") String issuer,
      @Value("${AUTH_AUDIENCE:emotion-diary-ai}") String audience,
      @Value("${AUTH_SIGNING_KEY_ID:account-v1}") String activeKid,
      @Value("${AUTH_ADDITIONAL_KEY_IDS:}") String additionalKids) {
    this.db = db;
    this.issuer = issuer;
    this.audience = audience;
    this.activeKid = activeKid;
    this.published = new LinkedHashSet<>();
    published.add(activeKid);
    Arrays.stream(additionalKids.split(","))
        .map(String::trim)
        .filter(value -> !value.isEmpty())
        .forEach(published::add);
    if (issuer.isBlank()
        || audience.isBlank()
        || published.size() > 10
        || published.stream().anyMatch(id -> !id.matches("[A-Za-z0-9_-]{1,64}"))) {
      throw new IllegalArgumentException("Invalid account signing settings");
    }
  }

  private List<RSAKey> readKey(String kid) {
    return db.query(
        "SELECT private_jwk FROM diary_accounts.signing_keys WHERE kid = ?",
        (row, index) -> {
          try {
            return RSAKey.parse(row.getString(1));
          } catch (ParseException e) {
            throw new IllegalStateException("Invalid stored signing key", e);
          }
        },
        kid);
  }

  // The database uniquely identifies each signing key across backend replicas and restarts.
  private RSAKey loadOrCreateKey(String kid) {
    List<RSAKey> stored = readKey(kid);
    if (stored.isEmpty()) {
      try {
        RSAKey generated =
            new RSAKeyGenerator(3072)
                .keyID(kid)
                .keyUse(KeyUse.SIGNATURE)
                .algorithm(JWSAlgorithm.RS256)
                .generate();
        db.update(
            "INSERT INTO diary_accounts.signing_keys(kid, private_jwk) VALUES (?, ?) ON CONFLICT DO NOTHING",
            kid,
            generated.toJSONString());
        stored = readKey(kid);
      } catch (JOSEException e) {
        throw new IllegalStateException("Account signing key generation failed", e);
      }
    }
    return stored.getFirst();
  }

  Map<String, Object> publicKeys() {
    return Map.of(
        "keys",
        published.stream()
            .map(this::loadOrCreateKey)
            .map(key -> key.toPublicJWK().toJSONObject())
            .toList());
  }

  String issue(String account, UUID session) {
    Instant now = Instant.now();
    JWTClaimsSet claims =
        new JWTClaimsSet.Builder()
            .issuer(issuer)
            .audience(audience)
            .subject(account)
            .claim("scope", "diary")
            .claim("sid", session.toString())
            .jwtID(UUID.randomUUID().toString())
            .issueTime(Date.from(now))
            .notBeforeTime(Date.from(now))
            .expirationTime(Date.from(now.plusSeconds(ACCESS_SECONDS)))
            .build();
    SignedJWT token =
        new SignedJWT(
            new JWSHeader.Builder(JWSAlgorithm.RS256)
                .keyID(activeKid)
                .type(new JOSEObjectType("at+jwt"))
                .build(),
            claims);
    try {
      token.sign(new RSASSASigner(loadOrCreateKey(activeKid)));
      return token.serialize();
    } catch (JOSEException e) {
      throw new IllegalStateException("Could not sign access token", e);
    }
  }

  JWTClaimsSet verify(String header) {
    if (header == null
        || header.length() > 8192
        || !header.regionMatches(true, 0, "Bearer ", 0, 7)) {
      throw AuthException.unauthorized();
    }
    try {
      SignedJWT token = SignedJWT.parse(header.substring(7));
      JWSHeader meta = token.getHeader();
      String kid = meta.getKeyID();
      if (!JWSAlgorithm.RS256.equals(meta.getAlgorithm())
          || !new JOSEObjectType("at+jwt").equals(meta.getType())
          || kid == null
          || !published.contains(kid)) throw AuthException.unauthorized();
      List<RSAKey> keys = readKey(kid);
      if (keys.isEmpty() || !token.verify(new RSASSAVerifier(keys.getFirst().toRSAPublicKey())))
        throw AuthException.unauthorized();
      JWTClaimsSet claims = token.getJWTClaimsSet();
      Date now = new Date();
      if (!issuer.equals(claims.getIssuer())
          || !claims.getAudience().contains(audience)
          || claims.getSubject() == null
          || !claims.getSubject().matches("account_[a-f0-9]{32}")
          || claims.getExpirationTime() == null
          || !claims.getExpirationTime().after(now)
          || claims.getNotBeforeTime() != null && claims.getNotBeforeTime().after(now)
          || claims.getIssueTime() == null
          || claims.getIssueTime().after(now)
          || !"diary".equals(claims.getStringClaim("scope"))) throw AuthException.unauthorized();
      return claims;
    } catch (ParseException | JOSEException e) {
      throw AuthException.unauthorized();
    }
  }
}
