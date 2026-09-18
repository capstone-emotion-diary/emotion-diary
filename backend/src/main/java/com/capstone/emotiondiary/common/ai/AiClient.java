package com.capstone.emotiondiary.common.ai;

import java.net.SocketTimeoutException;
import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

@Component
public class AiClient {

  private final RestClient restClient;

  public AiClient(@Qualifier("aiRestClient") RestClient restClient) {
    this.restClient = restClient;
  }

  public HealthResponse checkHealth() {
    try {
      ResponseEntity<HealthResponse> response =
          restClient
              .get()
              .uri("/health")
              .accept(MediaType.APPLICATION_JSON)
              .retrieve()
              .toEntity(HealthResponse.class);
      HealthResponse body = response.getBody();
      if (!response.getStatusCode().is2xxSuccessful()
          || body == null
          || !"UP".equals(body.status())) {
        throw new AiClientException(AiClientException.Reason.BAD_RESPONSE, null);
      }
      return body;
    } catch (RestClientException exception) {
      for (Throwable cause = exception; cause != null; cause = cause.getCause()) {
        if (cause instanceof SocketTimeoutException) {
          throw new AiClientException(AiClientException.Reason.TIMEOUT, exception);
        }
      }
      AiClientException.Reason reason =
          exception instanceof ResourceAccessException
              ? AiClientException.Reason.UNAVAILABLE
              : AiClientException.Reason.BAD_RESPONSE;
      throw new AiClientException(reason, exception);
    }
  }

  public record HealthResponse(String status) {}
}
