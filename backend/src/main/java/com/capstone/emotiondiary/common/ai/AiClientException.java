package com.capstone.emotiondiary.common.ai;

public class AiClientException extends RuntimeException {

  public enum Reason {
    UNAVAILABLE,
    TIMEOUT,
    BAD_RESPONSE
  }

  private final Reason reason;

  public AiClientException(Reason reason, Throwable cause) {
    super(reason.name(), cause);
    this.reason = reason;
  }

  public Reason getReason() {
    return reason;
  }
}
