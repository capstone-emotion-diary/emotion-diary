package com.capstone.emotiondiary.auth;

import org.springframework.http.HttpStatus;

public class AuthException extends RuntimeException {
  final HttpStatus status;

  AuthException(HttpStatus status, String code) {
    super(code);
    this.status = status;
  }

  static AuthException unauthorized() {
    return new AuthException(HttpStatus.UNAUTHORIZED, "unauthorized");
  }

  static AuthException invalidInput() {
    return new AuthException(HttpStatus.UNPROCESSABLE_ENTITY, "invalid_credentials_input");
  }
}
