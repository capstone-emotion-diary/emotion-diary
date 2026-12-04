package com.capstone.emotiondiary.auth;

import com.fasterxml.jackson.annotation.JsonProperty;
import com.nimbusds.jwt.JWTClaimsSet;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.text.ParseException;
import java.util.Base64;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.regex.Pattern;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.Pbkdf2PasswordEncoder;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class AuthService {
  private static final Pattern EMAIL =
      Pattern.compile(
          "[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+");
  private static final Pattern REFRESH = Pattern.compile("edr_[A-Za-z0-9_-]{43}");
  private final JdbcTemplate db;
  private final AccountTokens signer;
  private final SecureRandom random = new SecureRandom();
  private final Pbkdf2PasswordEncoder passwords =
      new Pbkdf2PasswordEncoder(
          "", 16, 600000, Pbkdf2PasswordEncoder.SecretKeyFactoryAlgorithm.PBKDF2WithHmacSHA256);
  private final String dummyHash = passwords.encode(UUID.randomUUID().toString());

  public AuthService(JdbcTemplate db, AccountTokens signer) {
    this.db = db;
    this.signer = signer;
  }

  public record Credentials(String email, String password) {}

  public record Refresh(@JsonProperty("refresh_token") String token) {}

  public record Tokens(
      AccountUser user,
      @JsonProperty("access_token") String accessToken,
      @JsonProperty("token_type") String tokenType,
      @JsonProperty("expires_in") long expiresIn,
      @JsonProperty("refresh_token") String refreshToken) {}

  private record Stored(AccountUser user, String passwordHash) {}

  private record Session(UUID id, AccountUser user) {}

  private static String validatedEmail(Credentials value) {
    if (value == null || value.email() == null || value.password() == null)
      throw AuthException.invalidInput();
    String email = value.email().strip().toLowerCase(Locale.ROOT);
    int passwordLength = value.password().codePointCount(0, value.password().length());
    if (email.length() > 254
        || email.indexOf('@') > 64
        || !EMAIL.matcher(email).matches()
        || passwordLength < 8
        || passwordLength > 128) throw AuthException.invalidInput();
    return email;
  }

  @Transactional
  public Tokens register(Credentials value) {
    String email = validatedEmail(value);
    AccountUser user =
        new AccountUser("account_" + UUID.randomUUID().toString().replace("-", ""), email);
    int inserted =
        db.update(
            "INSERT INTO diary_accounts.users(id,email,password_hash) VALUES(?,?,?) ON CONFLICT(email) DO NOTHING",
            user.id(),
            email,
            passwords.encode(value.password()));
    if (inserted == 0) throw new AuthException(HttpStatus.CONFLICT, "email_already_registered");
    return beginSession(user);
  }

  @Transactional
  public Tokens login(Credentials value) {
    String email = validatedEmail(value);
    List<Stored> rows =
        db.query(
            "SELECT id,email,password_hash FROM diary_accounts.users WHERE email=?",
            (row, index) ->
                new Stored(new AccountUser(row.getString(1), row.getString(2)), row.getString(3)),
            email);
    String hash = rows.isEmpty() ? dummyHash : rows.getFirst().passwordHash();
    if (!passwords.matches(value.password(), hash) || rows.isEmpty())
      throw new AuthException(HttpStatus.UNAUTHORIZED, "invalid_credentials");
    return beginSession(rows.getFirst().user());
  }

  private Tokens beginSession(AccountUser user) {
    UUID session = UUID.randomUUID();
    db.update("DELETE FROM diary_accounts.sessions WHERE expires_at <= CURRENT_TIMESTAMP");
    db.update(
        "INSERT INTO diary_accounts.sessions(id,user_id,expires_at) VALUES (?,?,CURRENT_TIMESTAMP + INTERVAL '30 days')",
        session,
        user.id());
    return issue(new Session(session, user));
  }

  private Tokens issue(Session session) {
    byte[] secret = new byte[32];
    random.nextBytes(secret);
    String refresh = "edr_" + Base64.getUrlEncoder().withoutPadding().encodeToString(secret);
    db.update(
        "INSERT INTO diary_accounts.refresh_tokens(digest,session_id) VALUES (?,?)",
        digest(refresh),
        session.id());
    return new Tokens(
        session.user(),
        signer.issue(session.user().id(), session.id()),
        "Bearer",
        AccountTokens.ACCESS_SECONDS,
        refresh);
  }

  private static String digest(String token) {
    if (token == null || !REFRESH.matcher(token).matches()) throw AuthException.unauthorized();
    try {
      return HexFormat.of()
          .formatHex(
              MessageDigest.getInstance("SHA-256")
                  .digest(token.getBytes(StandardCharsets.US_ASCII)));
    } catch (NoSuchAlgorithmException impossible) {
      throw new IllegalStateException(impossible);
    }
  }

  @Transactional
  public Tokens refresh(Refresh input) {
    String tokenHash = digest(input == null ? null : input.token());
    List<Session> rows =
        db.query(
            """
        SELECT s.id,u.id,u.email FROM diary_accounts.refresh_tokens r
        JOIN diary_accounts.sessions s ON s.id=r.session_id JOIN diary_accounts.users u ON u.id=s.user_id
        WHERE r.digest=? AND NOT r.consumed AND s.expires_at>CURRENT_TIMESTAMP FOR UPDATE OF s
        """,
            (row, i) ->
                new Session(
                    row.getObject(1, UUID.class),
                    new AccountUser(row.getString(2), row.getString(3))),
            tokenHash);
    if (rows.isEmpty()
        || db.update(
                "UPDATE diary_accounts.refresh_tokens SET consumed=true WHERE digest=? AND NOT consumed",
                tokenHash)
            != 1) throw AuthException.unauthorized();
    return issue(rows.getFirst());
  }

  @Transactional
  public void logout(Refresh input) {
    String tokenHash = digest(input == null ? null : input.token());
    db.update(
        "DELETE FROM diary_accounts.sessions WHERE id=(SELECT session_id FROM diary_accounts.refresh_tokens WHERE digest=?)",
        tokenHash);
  }

  public AccountUser accountForHeader(String header) {
    JWTClaimsSet claims = signer.verify(header);
    UUID sid;
    try {
      sid = UUID.fromString(claims.getStringClaim("sid"));
    } catch (ParseException | IllegalArgumentException | NullPointerException ex) {
      throw AuthException.unauthorized();
    }
    return db
        .query(
            """
        SELECT u.id,u.email FROM diary_accounts.sessions s JOIN diary_accounts.users u ON u.id=s.user_id
        WHERE s.id=? AND u.id=? AND s.expires_at>CURRENT_TIMESTAMP
        """,
            (row, i) -> new AccountUser(row.getString(1), row.getString(2)),
            sid,
            claims.getSubject())
        .stream()
        .findFirst()
        .orElseThrow(AuthException::unauthorized);
  }
}
