package com.capstone.emotiondiary.common.ai;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/ai")
public class AiHealthController {

  private final AiClient aiClient;

  public AiHealthController(AiClient aiClient) {
    this.aiClient = aiClient;
  }

  @GetMapping("/health")
  public AiClient.HealthResponse health() {
    return aiClient.checkHealth();
  }

  @ExceptionHandler(AiClientException.class)
  public ResponseEntity<ErrorResponse> handleAiError(AiClientException exception) {
    return switch (exception.getReason()) {
      case UNAVAILABLE ->
          ResponseEntity.status(HttpStatus.SERVICE_UNAVAILABLE)
              .body(new ErrorResponse("AI_UNAVAILABLE", "AI 서버에 연결할 수 없습니다."));
      case TIMEOUT ->
          ResponseEntity.status(HttpStatus.GATEWAY_TIMEOUT)
              .body(new ErrorResponse("AI_TIMEOUT", "AI 서버 응답 대기 시간이 초과되었습니다."));
      case BAD_RESPONSE ->
          ResponseEntity.status(HttpStatus.BAD_GATEWAY)
              .body(new ErrorResponse("AI_BAD_RESPONSE", "AI 서버에서 올바른 응답을 받지 못했습니다."));
    };
  }

  public record ErrorResponse(String code, String message) {}
}
