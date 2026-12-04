package com.capstone.emotiondiary.auth;

import java.net.URI;
import java.util.Arrays;
import java.util.Set;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Configuration;
import org.springframework.web.servlet.config.annotation.CorsRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;

@Configuration
class AccountCors implements WebMvcConfigurer {
  private final String[] origins;

  AccountCors(@Value("${AUTH_ALLOWED_ORIGINS:}") String settings) {
    origins =
        Arrays.stream(settings.split(","))
            .map(String::trim)
            .filter(value -> !value.isEmpty())
            .map(
                value -> {
                  URI uri = URI.create(value);
                  if (!Set.of("http", "https").contains(uri.getScheme())
                      || uri.getHost() == null
                      || uri.getUserInfo() != null
                      || !uri.getPath().isEmpty()
                      || uri.getQuery() != null
                      || uri.getFragment() != null
                      || value.contains("*"))
                    throw new IllegalArgumentException(
                        "AUTH_ALLOWED_ORIGINS must list exact HTTP origins");
                  return value;
                })
            .toArray(String[]::new);
  }

  @Override
  public void addCorsMappings(CorsRegistry registry) {
    if (origins.length > 0) {
      registry
          .addMapping("/api/auth/**")
          .allowedOrigins(origins)
          .allowedMethods("GET", "POST")
          .allowedHeaders("Authorization", "Content-Type");
    }
  }
}
