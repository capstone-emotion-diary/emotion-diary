package org.emotiondiary.nanobench;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.AtomicFile;
import android.view.WindowManager;
import android.widget.TextView;
import com.google.common.util.concurrent.ListenableFuture;
import com.google.mlkit.genai.common.DownloadCallback;
import com.google.mlkit.genai.common.FeatureStatus;
import com.google.mlkit.genai.common.GenAiException;
import com.google.mlkit.genai.prompt.Candidate;
import com.google.mlkit.genai.prompt.GenerateContentRequest;
import com.google.mlkit.genai.prompt.GenerateContentResponse;
import com.google.mlkit.genai.prompt.Generation;
import com.google.mlkit.genai.prompt.SystemInstruction;
import com.google.mlkit.genai.prompt.TextPart;
import com.google.mlkit.genai.prompt.java.GenerativeModelFutures;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicLong;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Foreground-only lab APK; receives only bundled synthetic requests and never issues a masked
 * message.
 */
public final class NanoActivity extends Activity {
  private final ExecutorService worker = Executors.newSingleThreadExecutor();
  private final JSONObject report = new JSONObject();
  private TextView view;
  private boolean started;
  private volatile boolean foreground;

  @Override
  public void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    view = new TextView(this);
    view.setText("Checking on-device identity model");
    setContentView(view);
  }

  @Override
  public void onResume() {
    super.onResume();
    foreground = true;
  }

  @Override
  public void onPause() {
    foreground = false;
    super.onPause();
  }

  @Override
  public void onWindowFocusChanged(boolean focus) {
    super.onWindowFocusChanged(focus);
    if (focus && foreground && !started) {
      started = true;
      worker.execute(this::run);
    }
  }

  @Override
  public void onDestroy() {
    worker.shutdownNow();
    super.onDestroy();
  }

  private static <T> T await(ListenableFuture<T> future, int seconds) throws Exception {
    try {
      return future.get(seconds, TimeUnit.SECONDS);
    } catch (TimeoutException | InterruptedException error) {
      future.cancel(true);
      throw error;
    }
  }

  private static long elapsed(long from) {
    return SystemClock.elapsedRealtime() - from;
  }

  private static JSONObject errorInfo(Throwable error) throws Exception {
    while (error instanceof ExecutionException && error.getCause() != null)
      error = error.getCause();
    JSONObject obj =
        new JSONObject()
            .put("type", error.getClass().getName())
            .put("message", String.valueOf(error.getMessage()));
    if (error instanceof GenAiException) {
      GenAiException e = (GenAiException) error;
      obj.put("mlkitCode", e.getErrorCode())
          .put("aiCoreCode", e.getAiCoreErrorCode())
          .put("aiCoreType", e.getAiCoreErrorType());
    }
    return obj;
  }

  private void checkpoint(String state) throws Exception {
    report.put("state", state).put("updatedEpochMs", System.currentTimeMillis());
    AtomicFile file = new AtomicFile(new File(getFilesDir(), "nano-report.json"));
    FileOutputStream output = file.startWrite();
    try {
      output.write(report.toString().getBytes(StandardCharsets.UTF_8));
      file.finishWrite(output);
    } catch (Exception error) {
      file.failWrite(output);
      throw error;
    }
    StringBuilder summary = new StringBuilder("Local identity benchmark · ").append(state);
    for (String key :
        new String[] {"model", "initialStatus", "finalStatus", "baseModel", "statusMs", "error"}) {
      if (report.has(key)) summary.append("\n").append(key).append("  ").append(report.opt(key));
    }
    JSONArray samples = report.optJSONArray("samples");
    if (samples != null) {
      for (int i = 0; i < samples.length(); i++) {
        JSONObject s = samples.getJSONObject(i);
        if (s.has("totalJudgeMs"))
          summary
              .append("\n")
              .append(s.optString("case"))
              .append(" / ")
              .append(s.optBoolean("ok") ? "valid" : "error")
              .append(" / ")
              .append(s.optLong("totalJudgeMs"))
              .append(" ms");
      }
    }
    runOnUiThread(() -> view.setText(summary.toString()));
  }

  private static String statusLabel(int value) {
    switch (value) {
      case FeatureStatus.AVAILABLE:
        return "AVAILABLE";
      case FeatureStatus.DOWNLOADABLE:
        return "DOWNLOADABLE";
      case FeatureStatus.DOWNLOADING:
        return "DOWNLOADING";
      case FeatureStatus.UNAVAILABLE:
        return "UNAVAILABLE";
      default:
        return "UNKNOWN_" + value;
    }
  }

  private void run() {
    GenerativeModelFutures client = null;
    try {
      report
          .put("model", Build.MODEL)
          .put("sdk", Build.VERSION.SDK_INT)
          .put("mlkitArtifact", "com.google.mlkit:genai-prompt:1.0.0-beta5")
          .put(
              "scope",
              "Device identity judge only; synthetic input, excluded detector, E5, SQLite, network"
                  + " and model setup.");
      checkpoint("checking_status");
      client = GenerativeModelFutures.from(Generation.INSTANCE.getClient());
      long start = SystemClock.elapsedRealtime();
      int status = await(client.checkStatus(), 100);
      report.put("initialStatus", statusLabel(status)).put("statusMs", elapsed(start));
      if (status == FeatureStatus.DOWNLOADABLE || status == FeatureStatus.DOWNLOADING) {
        checkpoint("provisioning");
        start = SystemClock.elapsedRealtime();
        await(client.download(new DownloadCallback() {}), 300);
        report.put("provisionMs", elapsed(start));
        status = await(client.checkStatus(), 60);
      }
      report.put("finalStatus", statusLabel(status));
      if (status != FeatureStatus.AVAILABLE) {
        checkpoint("not_available");
        return;
      }
      report.put("baseModel", await(client.getBaseModelName(), 45));
      boolean nativeSystem = await(client.isSystemPromptAvailable(), 45);
      report.put("nativeSystem", nativeSystem).put("maxTokens", await(client.getTokenLimit(), 45));
      checkpoint("warming_up");
      start = SystemClock.elapsedRealtime();
      await(client.warmup(), 120);
      report.put("warmupMs", elapsed(start));
      JSONArray requests;
      try (java.io.InputStream stream = getAssets().open("requests.json")) {
        requests = new JSONArray(new String(stream.readAllBytes(), StandardCharsets.UTF_8));
      }
      JSONArray rows = new JSONArray();
      report.put("samples", rows);
      int repeat = Math.max(1, Math.min(3, getIntent().getIntExtra("repeats", 1)));
      for (int run = 0; run < repeat; run++) {
        for (int ix = 0; ix < requests.length(); ix++) {
          if (!foreground) throw new IllegalStateException("app_not_foreground");
          JSONObject fixture = requests.getJSONObject((ix + run) % requests.length());
          JSONObject row =
              new JSONObject().put("case", fixture.getString("case")).put("repetition", run);
          rows.put(row);
          PowerManager pm = getSystemService(PowerManager.class);
          row.put("thermalStatus", pm.getCurrentThermalStatus());
          checkpoint("judging_" + row.getString("case"));
          long total = SystemClock.elapsedRealtime();
          try {
            JSONArray stages = new JSONArray();
            row.put("stages", stages);
            String response = null;
            if (fixture.has("short")) {
              JSONObject s = fixture.getJSONObject("short");
              JSONObject first = invoke(client, fixture, s, nativeSystem);
              stages.put(first);
              if (first.optBoolean("valid") && !first.optBoolean("unresolved")) {
                response = first.getString("text");
                row.put("format", "short");
              }
            }
            if (response == null) {
              JSONObject last =
                  invoke(client, fixture, fixture.getJSONObject("full"), nativeSystem);
              stages.put(last);
              row.put("format", "original");
              if (!last.getBoolean("valid"))
                throw new IllegalArgumentException("invalid_identity_contract");
              response = last.getString("text");
            }
            row.put("response", response).put("ok", true);
          } catch (Exception error) {
            row.put("error", errorInfo(error)).put("ok", false);
          }
          row.put("totalJudgeMs", elapsed(total));
          checkpoint("sample_saved");
        }
      }
      checkpoint("completed");
    } catch (Exception error) {
      try {
        report.put("error", errorInfo(error));
        checkpoint("failed");
      } catch (Exception writeFailure) {
        android.util.Log.e("NanoBench", "Cannot save benchmark report", writeFailure);
      }
    } finally {
      if (client != null) client.getGenerativeModel().close();
    }
  }

  private JSONObject invoke(
      GenerativeModelFutures client, JSONObject fixture, JSONObject stage, boolean nativeSystem)
      throws Exception {
    if (!foreground) throw new IllegalStateException("app_not_foreground");
    String system = fixture.getString("system").replace(" /no_think", "");
    String prompt = stage.getString("prompt");
    GenerateContentRequest.Builder b =
        nativeSystem
            ? new GenerateContentRequest.Builder(
                new SystemInstruction(system), new TextPart(prompt))
            : new GenerateContentRequest.Builder(new TextPart(system + "\n\n" + prompt));
    b.setTemperature(0.0f);
    b.setTopK(1);
    b.setCandidateCount(1);
    b.setMaxOutputTokens(768);
    GenerateContentRequest req = b.build();
    AtomicLong first = new AtomicLong(-1);
    long start = SystemClock.elapsedRealtime();
    GenerateContentResponse response =
        await(
            client.generateContent(
                req,
                text -> {
                  if (!text.isEmpty()) first.compareAndSet(-1, elapsed(start));
                }),
            120);
    JSONObject out =
        new JSONObject().put("durationMs", elapsed(start)).put("firstTextMs", first.get());
    if (response.getCandidates().size() != 1) return out.put("valid", false);
    Candidate c = response.getCandidates().get(0);
    String text = c.getText();
    out.put("finishReason", c.getFinishReason()).put("text", text);
    if (c.getFinishReason() != null && c.getFinishReason() != Candidate.FinishReason.STOP)
      return out.put("valid", false);
    try {
      boolean unresolved =
          org.emotiondiary.identitybench.IdentityOutput.validateDecision(
              text, new JSONObject(prompt));
      out.put("unresolved", unresolved).put("valid", true);
    } catch (Exception invalid) {
      out.put("valid", false);
    }
    return out;
  }
}
