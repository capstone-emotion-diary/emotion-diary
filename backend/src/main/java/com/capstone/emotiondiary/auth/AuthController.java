package com.capstone.emotiondiary.auth;

import java.util.Map;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class AuthController {
  private final AuthService service;
  private final AccountTokens keys;

  AuthController(AuthService service, AccountTokens keys) {
    this.service = service;
    this.keys = keys;
  }

  @PostMapping("/api/auth/register")
  public ResponseEntity<AuthService.Tokens> register(@RequestBody AuthService.Credentials input) {
    return ResponseEntity.status(HttpStatus.CREATED)
        .cacheControl(CacheControl.noStore())
        .body(service.register(input));
  }

  @PostMapping("/api/auth/login")
  public ResponseEntity<AuthService.Tokens> login(@RequestBody AuthService.Credentials input) {
    return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(service.login(input));
  }

  @PostMapping("/api/auth/refresh")
  public ResponseEntity<AuthService.Tokens> refresh(@RequestBody AuthService.Refresh input) {
    return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(service.refresh(input));
  }

  @PostMapping("/api/auth/logout")
  @ResponseStatus(HttpStatus.NO_CONTENT)
  public void logout(@RequestBody AuthService.Refresh input) {
    service.logout(input);
  }

  @GetMapping("/api/auth/me")
  public ResponseEntity<Map<String, AccountUser>> me(
      @RequestHeader(value = "Authorization", required = false) String header) {
    return ResponseEntity.ok()
        .cacheControl(CacheControl.noStore())
        .body(Map.of("user", service.accountForHeader(header)));
  }

  @GetMapping("/.well-known/jwks.json")
  public Map<String, Object> keys() {
    return keys.publicKeys();
  }

  @ExceptionHandler(AuthException.class)
  public ResponseEntity<Map<String, String>> failure(AuthException ex) {
    return ResponseEntity.status(ex.status)
        .cacheControl(CacheControl.noStore())
        .body(Map.of("error", ex.getMessage()));
  }
}
