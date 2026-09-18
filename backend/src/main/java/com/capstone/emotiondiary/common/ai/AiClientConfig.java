package com.capstone.emotiondiary.common.ai;

import java.net.URI;
import java.time.Duration;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.util.Assert;
import org.springframework.web.client.RestClient;

@Configuration
@EnableConfigurationProperties(AiClientProperties.class)
public class AiClientConfig {

  @Bean
  public RestClient aiRestClient(RestClient.Builder builder, AiClientProperties properties) {
    URI baseUrl = properties.baseUrl();
    Duration connectTimeout = properties.connectTimeout();
    Duration readTimeout = properties.readTimeout();
    Assert.isTrue(
        ("http".equals(baseUrl.getScheme()) || "https".equals(baseUrl.getScheme()))
            && baseUrl.getHost() != null,
        "ai.base-url must be an absolute HTTP(S) URL");
    validateTimeout(connectTimeout);
    validateTimeout(readTimeout);
    SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
    factory.setConnectTimeout(connectTimeout);
    factory.setReadTimeout(readTimeout);
    return builder.baseUrl(baseUrl.toString()).requestFactory(factory).build();
  }

  private static void validateTimeout(Duration timeout) {
    Assert.isTrue(
        timeout.toMillis() > 0 && timeout.toMillis() <= Integer.MAX_VALUE,
        "AI timeouts must be between 1ms and 2147483647ms");
  }
}
