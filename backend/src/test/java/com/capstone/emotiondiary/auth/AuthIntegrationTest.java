package com.capstone.emotiondiary.auth;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.nimbusds.jose.crypto.RSASSAVerifier;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jwt.SignedJWT;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;

@SpringBootTest
@ActiveProfiles("local")
class AuthIntegrationTest {
  @Autowired private AuthService accounts;
  @Autowired private AccountTokens keys;

  private AuthService.Credentials credentials() {
    return new AuthService.Credentials(
        "user-" + UUID.randomUUID() + "@example.test", "test-passphrase");
  }

  @Test
  void signsVerifiableAccessTokensAndRotatesRefreshOnlyOnce() throws Exception {
    var credentials = credentials();
    var first = accounts.register(credentials);
    var other = accounts.register(credentials());
    assertThat(other.user().id()).isNotEqualTo(first.user().id());
    assertThat(accounts.login(credentials).user()).isEqualTo(first.user());
    assertThatThrownBy(() -> accounts.register(credentials)).isInstanceOf(AuthException.class);
    var signed = SignedJWT.parse(first.accessToken());
    var jwk =
        JWKSet.parse(keys.publicKeys()).getKeyByKeyId(signed.getHeader().getKeyID()).toRSAKey();
    assertThat(jwk.isPrivate()).isFalse();
    assertThat(signed.verify(new RSASSAVerifier(jwk))).isTrue();
    assertThat(signed.getJWTClaimsSet().getSubject()).isEqualTo(first.user().id());
    var refreshed = accounts.refresh(new AuthService.Refresh(first.refreshToken()));
    assertThat(refreshed.accessToken()).isNotEqualTo(first.accessToken());
    assertThat(refreshed.refreshToken()).isNotEqualTo(first.refreshToken());
    assertThatThrownBy(() -> accounts.refresh(new AuthService.Refresh(first.refreshToken())))
        .isInstanceOf(AuthException.class);
    accounts.logout(new AuthService.Refresh(refreshed.refreshToken()));
    assertThatThrownBy(() -> accounts.refresh(new AuthService.Refresh(refreshed.refreshToken())))
        .isInstanceOf(AuthException.class);
    assertThatThrownBy(() -> accounts.accountForHeader("Bearer " + refreshed.accessToken()))
        .isInstanceOf(AuthException.class);
    assertThat(accounts.accountForHeader("Bearer " + other.accessToken())).isEqualTo(other.user());
  }

  @Test
  void concurrentRotationIssuesOneRefreshCredential() throws Exception {
    var session = accounts.register(credentials());
    var gate = new CountDownLatch(1);
    Callable<Boolean> rotate =
        () -> {
          gate.await();
          try {
            accounts.refresh(new AuthService.Refresh(session.refreshToken()));
            return true;
          } catch (AuthException expected) {
            return false;
          }
        };
    try (var executor = Executors.newFixedThreadPool(2)) {
      var first = executor.submit(rotate);
      var second = executor.submit(rotate);
      gate.countDown();
      assertThat(first.get()).isNotEqualTo(second.get());
    }
  }
}
