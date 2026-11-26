package org.emotiondiary.gemmabench;

import android.app.Activity;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.AtomicFile;
import android.view.WindowManager;
import android.widget.TextView;
import com.google.ai.edge.litertlm.Backend;
import com.google.ai.edge.litertlm.Content;
import com.google.ai.edge.litertlm.Contents;
import com.google.ai.edge.litertlm.Conversation;
import com.google.ai.edge.litertlm.ConversationConfig;
import com.google.ai.edge.litertlm.Engine;
import com.google.ai.edge.litertlm.EngineConfig;
import com.google.ai.edge.litertlm.LogSeverity;
import com.google.ai.edge.litertlm.Message;
import com.google.ai.edge.litertlm.MessageCallback;
import com.google.ai.edge.litertlm.ResponseFormat;
import com.google.ai.edge.litertlm.SamplerConfig;
import com.google.ai.edge.litertlm.SpeculativeDecodingConfig;
import com.google.ai.edge.litertlm.SpeculativeDecodingMode;
import com.google.ai.edge.litertlm.ThinkingConfig;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.util.Collections;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import org.emotiondiary.identitybench.IdentityOutput;
import org.json.JSONArray;
import org.json.JSONObject;

public final class GemmaActivity extends Activity {
  static final String REV = "2e12bfd869b2962984f97a1f2a26807316d534cc";

  enum Weight {
    ANDROID(
        "gemma-4-E2B-it.litertlm",
        "model-standard.litertlm",
        2588147712L,
        "181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c"),
    GPU(
        "gemma-4-E2B-it-gpu.litertlm",
        "model.litertlm",
        2340870772L,
        "d3cfec6ae2e027a994e51366d44dbf522ec7531a4a35fbbfcd3e9cc9b927afc1");
    final String remote, local, sha;
    final long length;

    Weight(String remote, String local, long length, String sha) {
      this.remote = remote;
      this.local = local;
      this.length = length;
      this.sha = sha;
    }
  }

  private final JSONObject report = new JSONObject();
  private TextView view;
  private volatile boolean foreground;
  private boolean started;
  private boolean jsonMode;

  private static String responseSchema() throws Exception {
    JSONObject fields = new JSONObject();
    JSONArray required = new JSONArray();
    for (String key : new String[] {"mention_id", "action", "target", "evidence"}) {
      fields.put(key, new JSONObject().put("type", "string"));
      required.put(key);
    }
    JSONObject item =
        new JSONObject()
            .put("type", "object")
            .put("properties", fields)
            .put("required", required)
            .put("additionalProperties", false);
    JSONObject decisions = new JSONObject().put("type", "array").put("items", item);
    return new JSONObject()
        .put("type", "object")
        .put("properties", new JSONObject().put("decisions", decisions))
        .put("required", new JSONArray().put("decisions"))
        .put("additionalProperties", false)
        .toString();
  }

  @Override
  public void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    view = new TextView(this);
    view.setTextIsSelectable(true);
    view.setText("Gemma on-device benchmark");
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
      new Thread(this::run, "gemma-identity").start();
    }
  }

  private static long ms(long start) {
    return SystemClock.elapsedRealtime() - start;
  }

  private void save(String state) throws Exception {
    report.put("state", state).put("updatedEpochMs", System.currentTimeMillis());
    AtomicFile file = new AtomicFile(new File(getFilesDir(), "gemma-report.json"));
    FileOutputStream out = file.startWrite();
    try {
      out.write(report.toString().getBytes(StandardCharsets.UTF_8));
      file.finishWrite(out);
    } catch (Exception e) {
      file.failWrite(out);
      throw e;
    }
    String label =
        state
            + "\n"
            + report.optString("error")
            + "\n"
            + report.optLong("downloadedBytes", 0)
            + " bytes";
    runOnUiThread(() -> view.setText("Gemma local identity benchmark\n" + label));
  }

  private File model(Weight weight) throws Exception {
    File finalFile = new File(getFilesDir(), weight.local);
    File tmp = new File(getFilesDir(), weight.local + ".part");
    File source = finalFile;
    if (!finalFile.exists()) {
      source = tmp;
      save("downloading");
      long offset = tmp.exists() ? tmp.length() : 0;
      URL url =
          new URL(
              "https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm/resolve/"
                  + REV
                  + "/"
                  + weight.remote);
      HttpURLConnection conn = null;
      for (int i = 0; i < 8; i++) {
        if (!"https".equals(url.getProtocol())) throw new IllegalStateException("HTTPS required");
        conn = (HttpURLConnection) url.openConnection();
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(30000);
        conn.setReadTimeout(90000);
        if (offset > 0) conn.setRequestProperty("Range", "bytes=" + offset + "-");
        int status = conn.getResponseCode();
        if (status >= 300 && status < 400) {
          String dest = conn.getHeaderField("Location");
          conn.disconnect();
          if (dest == null) throw new IllegalStateException("missing redirect");
          url = new URL(url, dest);
          continue;
        }
        if (status == 200) offset = 0;
        else if (status != 206
            || !String.valueOf(conn.getHeaderField("Content-Range"))
                .startsWith("bytes " + offset + "-"))
          throw new IllegalStateException("weight HTTP status " + status);
        try (InputStream in = conn.getInputStream();
            FileOutputStream output = new FileOutputStream(tmp, offset > 0)) {
          byte[] block = new byte[262144];
          int n;
          long written = offset, last = 0;
          while ((n = in.read(block)) != -1) {
            written += n;
            if (written > weight.length) throw new IllegalStateException("weight size");
            output.write(block, 0, n);
            if (SystemClock.elapsedRealtime() - last > 5000) {
              report.put("downloadedBytes", written);
              save("downloading");
              last = SystemClock.elapsedRealtime();
            }
          }
        } finally {
          conn.disconnect();
        }
        break;
      }
    }
    save("hashing");
    if (source.length() != weight.length)
      throw new IllegalStateException("wrong weight length " + source.length());
    MessageDigest digest = MessageDigest.getInstance("SHA-256");
    try (DigestInputStream stream =
        new DigestInputStream(Files.newInputStream(source.toPath()), digest)) {
      byte[] block = new byte[524288];
      while (stream.read(block) != -1) {}
    }
    StringBuilder sha = new StringBuilder();
    for (byte b : digest.digest()) sha.append(String.format(Locale.ROOT, "%02x", b & 255));
    if (!weight.sha.contentEquals(sha)) throw new IllegalStateException("weight digest mismatch");
    if (!source.equals(finalFile))
      Files.move(tmp.toPath(), finalFile.toPath(), StandardCopyOption.ATOMIC_MOVE);
    report.put("weightSha256", weight.sha);
    return finalFile;
  }

  private JSONObject generation(Engine engine, String system, String prompt, boolean identity)
      throws Exception {
    if (!foreground) throw new IllegalStateException("not foreground");
    long start = SystemClock.elapsedRealtime();
    ConversationConfig config =
        new ConversationConfig(
            Contents.Companion.of(system),
            Collections.emptyList(),
            Collections.emptyList(),
            new SamplerConfig(1, 1.0, 0.0, 0),
            true,
            null,
            Collections.emptyMap(),
            null,
            false,
            null,
            null,
            identity && jsonMode);
    try (Conversation c = engine.createConversation(config)) {
      StringBuffer body = new StringBuffer();
      AtomicLong first = new AtomicLong(-1);
      AtomicReference<Throwable> error = new AtomicReference<>();
      CountDownLatch done = new CountDownLatch(1);
      c.sendMessageAsync(
          prompt,
          new MessageCallback() {
            public void onMessage(Message m) {
              for (Content part : m.getContents().getContents())
                if (part instanceof Content.Text) {
                  String text = ((Content.Text) part).getText();
                  if (!text.isEmpty()) {
                    first.compareAndSet(-1, ms(start));
                    body.append(text);
                  }
                }
            }

            public void onDone() {
              done.countDown();
            }

            public void onError(Throwable e) {
              error.set(e);
              done.countDown();
            }
          },
          Collections.emptyMap(),
          null,
          null,
          null,
          identity ? 768 : 16,
          new ThinkingConfig(false),
          identity && jsonMode ? ResponseFormat.json(responseSchema()) : null);
      if (!done.await(150, TimeUnit.SECONDS)) {
        c.cancelProcess();
        throw new TimeoutException("generation timeout");
      }
      if (error.get() != null) throw new IllegalStateException("inference failed", error.get());
      String answer = body.toString();
      JSONObject result =
          new JSONObject()
              .put("durationMs", ms(start))
              .put("firstTextMs", first.get())
              .put("text", answer);
      if (identity) {
        try {
          result
              .put("unresolved", IdentityOutput.validateDecision(answer, new JSONObject(prompt)))
              .put("valid", true);
        } catch (Exception invalid) {
          result.put("valid", false);
        }
      }
      return result;
    }
  }

  private void run() {
    try {
      report
          .put("model", Build.MODEL)
          .put("sdk", Build.VERSION.SDK_INT)
          .put("artifact", "com.google.ai.edge.litertlm:litertlm-android:0.20.0")
          .put("modelRevision", REV)
          .put("backendRequested", "GPU")
          .put("scope", "Synthetic device judge; no end-to-end pipeline latency.");
      Weight weight =
          "gpu".equals(getIntent().getStringExtra("profile")) ? Weight.GPU : Weight.ANDROID;
      jsonMode = getIntent().getBooleanExtra("jsonMode", false);
      boolean holdout = getIntent().getBooleanExtra("holdout", false);
      boolean speculate = getIntent().getBooleanExtra("speculate", false);
      String fixtureAsset = holdout ? "holdout19.json" : "requests.json";
      int times = holdout ? 1 : Math.max(1, Math.min(3, getIntent().getIntExtra("repeats", 2)));
      report
          .put("weightVariant", weight.remote)
          .put("jsonSchema", jsonMode)
          .put("fixtureAsset", fixtureAsset)
          .put("speculativeRequested", speculate)
          .put("requestedRepetitions", times);
      save("starting");
      File file = model(weight);
      if (getIntent().getBooleanExtra("stageOnly", false)) {
        save("staged");
        return;
      }
      long start = SystemClock.elapsedRealtime();
      save("initializing");
      Engine.Companion.setNativeMinLogSeverity(LogSeverity.INFO);
      EngineConfig conf =
          new EngineConfig(
              file.getAbsolutePath(),
              new Backend.GPU(),
              null,
              null,
              4096,
              null,
              getCacheDir().getAbsolutePath(),
              null,
              speculate ? new SpeculativeDecodingConfig(SpeculativeDecodingMode.ON) : null);
      try (Engine engine = new Engine(conf)) {
        engine.initialize();
        report.put("initializeMs", ms(start));
        save("warmup");
        report.put("warmup", generation(engine, "간단히 답하세요.", "2 더하기 2는?", false));
        JSONArray requests;
        try (InputStream is = getAssets().open(fixtureAsset)) {
          requests = new JSONArray(new String(is.readAllBytes(), StandardCharsets.UTF_8));
        }
        if (holdout && requests.length() != 19)
          throw new IllegalStateException("expected 19 holdout cases");
        JSONArray rows = new JSONArray();
        report.put("samples", rows);
        for (int k = 0; k < times; k++)
          for (int i = 0; i < requests.length(); i++) {
            JSONObject r = requests.getJSONObject((k + i) % requests.length());
            JSONObject row = new JSONObject().put("case", r.getString("case")).put("repetition", k);
            JSONArray stages = new JSONArray();
            row.put("stages", stages);
            rows.put(row);
            save("judging_" + r.getString("case"));
            String system = r.getString("system").replace(" /no_think", "");
            row.put(
                "thermalStatus", getSystemService(PowerManager.class).getCurrentThermalStatus());
            long t = SystemClock.elapsedRealtime();
            try {
              JSONObject chosen = null;
              if (r.has("short")) {
                JSONObject first =
                    generation(engine, system, r.getJSONObject("short").getString("prompt"), true);
                stages.put(first);
                if (first.optBoolean("valid") && !first.optBoolean("unresolved")) {
                  chosen = first;
                  row.put("format", "short");
                }
              }
              if (chosen == null) {
                chosen =
                    generation(engine, system, r.getJSONObject("full").getString("prompt"), true);
                stages.put(chosen);
                row.put("format", "original");
              }
              row.put("ok", chosen.optBoolean("valid")).put("response", chosen.getString("text"));
            } catch (Exception e) {
              row.put("ok", false).put("error", new JSONObject().put("type", e.toString()));
            }
            row.put("totalJudgeMs", ms(t));
            save("sample_saved");
          }
        save("completed");
      }
    } catch (Throwable e) {
      try {
        report.put("error", android.util.Log.getStackTraceString(e));
        save("failed");
      } catch (Exception write) {
        android.util.Log.e("GemmaBench", "cannot persist status", write);
      }
    }
  }
}
