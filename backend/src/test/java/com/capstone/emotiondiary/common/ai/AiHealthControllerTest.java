package com.capstone.emotiondiary.common.ai;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatIllegalArgumentException;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.client.RestClient;

@Timeout(15)
class AiHealthControllerTest {

  private HttpServer server;
  private ExecutorService executor;
  private MockMvc mvc;
  private final CountDownLatch release = new CountDownLatch(1);
  private volatile int responseStatus = 200;
  private volatile String responseBody = "{\"status\":\"UP\"}";
  private volatile boolean delayHeaders;
  private volatile boolean delayBody;

  @BeforeEach
  void setUp() throws IOException {
    server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
    executor = Executors.newCachedThreadPool();
    server.setExecutor(executor);
    server.createContext("/health", this::respond);
    server.start();
    RestClient client =
        new AiClientConfig()
            .aiRestClient(
                RestClient.builder(),
                new AiClientProperties(
                    URI.create("http://127.0.0.1:" + server.getAddress().getPort()),
                    Duration.ofSeconds(1),
                    Duration.ofMillis(500)));
    mvc = MockMvcBuilders.standaloneSetup(new AiHealthController(new AiClient(client))).build();
  }

  @AfterEach
  void tearDown() {
    release.countDown();
    if (server != null) {
      server.stop(0);
    }
    executor.shutdownNow();
  }

  @Test
  void returnsFastApiHealth() throws Exception {
    mvc.perform(get("/api/ai/health"))
        .andExpect(status().isOk())
        .andExpect(jsonPath("$.status").value("UP"));
  }

  @Test
  void returnsUnavailableWhenConnectionIsRefused() throws Exception {
    server.stop(0);
    server = null;
    mvc.perform(get("/api/ai/health"))
        .andExpect(status().isServiceUnavailable())
        .andExpect(jsonPath("$.code").value("AI_UNAVAILABLE"))
        .andExpect(jsonPath("$.message").value("AI 서버에 연결할 수 없습니다."));
  }

  @ParameterizedTest
  @ValueSource(ints = {400, 500, 503})
  void mapsUpstreamErrorsWithoutLeakingTheirBody(int httpStatus) throws Exception {
    responseStatus = httpStatus;
    responseBody = "{\"detail\":\"private-upstream-details\"}";
    mvc.perform(get("/api/ai/health"))
        .andExpect(status().isBadGateway())
        .andExpect(jsonPath("$.code").value("AI_BAD_RESPONSE"))
        .andExpect(jsonPath("$.detail").doesNotExist());
  }

  @ParameterizedTest
  @ValueSource(strings = {"not-json", "{}", "{\"status\":\"DOWN\"}", "null", ""})
  void rejectsInvalidHealthResponses(String body) throws Exception {
    responseBody = body;
    mvc.perform(get("/api/ai/health"))
        .andExpect(status().isBadGateway())
        .andExpect(jsonPath("$.code").value("AI_BAD_RESPONSE"));
  }

  @ParameterizedTest
  @ValueSource(booleans = {false, true})
  void timesOutWhileWaitingForHeadersOrBody(boolean afterHeaders) throws Exception {
    delayHeaders = !afterHeaders;
    delayBody = afterHeaders;
    long started = System.nanoTime();
    mvc.perform(get("/api/ai/health"))
        .andExpect(status().isGatewayTimeout())
        .andExpect(jsonPath("$.code").value("AI_TIMEOUT"));
    assertThat(Duration.ofNanos(System.nanoTime() - started)).isLessThan(Duration.ofSeconds(5));
  }

  @Test
  void rejectsInfiniteTimeoutSettings() {
    assertThatIllegalArgumentException()
        .isThrownBy(
            () ->
                new AiClientConfig()
                    .aiRestClient(
                        RestClient.builder(),
                        new AiClientProperties(
                            URI.create("http://127.0.0.1:8000"),
                            Duration.ofSeconds(1),
                            Duration.ZERO)));
  }

  private void respond(HttpExchange exchange) throws IOException {
    try {
      if (delayHeaders) {
        release.await(8, TimeUnit.SECONDS);
      }
      byte[] bytes = responseBody.getBytes(StandardCharsets.UTF_8);
      exchange.getResponseHeaders().set("Content-Type", "application/json");
      exchange.sendResponseHeaders(responseStatus, bytes.length == 0 ? -1 : bytes.length);
      if (delayBody) {
        release.await(8, TimeUnit.SECONDS);
      }
      if (bytes.length > 0) {
        exchange.getResponseBody().write(bytes);
      }
    } catch (InterruptedException exception) {
      Thread.currentThread().interrupt();
    } finally {
      exchange.close();
    }
  }
}
