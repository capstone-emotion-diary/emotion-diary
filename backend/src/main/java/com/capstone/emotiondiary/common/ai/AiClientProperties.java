package com.capstone.emotiondiary.common.ai;

import java.net.URI;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

@ConfigurationProperties("ai")
public record AiClientProperties(URI baseUrl, Duration connectTimeout, Duration readTimeout) {}
