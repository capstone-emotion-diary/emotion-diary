package org.emotiondiary.chatbaseline;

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
import com.google.ai.edge.litertlm.SamplerConfig;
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
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * 로컬 LLM 단독 대화 기준선. 마스킹·서버·외부 LLM 없이 기기 안의 Gemma 4 E2B만으로 가상 시나리오의 사용자 발화를 차례로 보내고, 발화마다 응답
 * 시간과 답변 원문을 files/chat-report.json에 남긴다.
 *
 * <p>모델 다운로드·해시 검증·엔진 설정은 app/tests/device/gemma 의 GemmaActivity와 같다.
 */
public final class ChatActivity extends Activity {
  static final String REV = "2e12bfd869b2962984f97a1f2a26807316d534cc";
  static final String REMOTE = "gemma-4-E2B-it.litertlm";
  static final String LOCAL = "model-standard.litertlm";
  static final long LENGTH = 2588147712L;
  static final String SHA = "181938105e0eefd105961417e8da75903eacda102c4fce9ce90f50b97139a63c";

  private final JSONObject report = new JSONObject();
  private TextView view;
  private volatile boolean foreground;
  private boolean started;
  private int maxTokens;

  @Override
  public void onCreate(Bundle state) {
    super.onCreate(state);
    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    view = new TextView(this);
    view.setTextIsSelectable(true);
    view.setText("Local-only chat baseline");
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
      new Thread(this::run, "chat-baseline").start();
    }
  }

  private static long ms(long start) {
    return SystemClock.elapsedRealtime() - start;
  }

  private void save(String state) throws Exception {
    report.put("state", state).put("updatedEpochMs", System.currentTimeMillis());
    AtomicFile file = new AtomicFile(new File(getFilesDir(), "chat-report.json"));
    FileOutputStream out = file.startWrite();
    try {
      out.write(report.toString().getBytes(StandardCharsets.UTF_8));
      file.finishWrite(out);
    } catch (Exception e) {
      file.failWrite(out);
      throw e;
    }
    String label = state + "\n" + report.optString("error");
    runOnUiThread(() -> view.setText("Local-only chat baseline\n" + label));
  }

  private File model() throws Exception {
    File finalFile = new File(getFilesDir(), LOCAL);
    File tmp = new File(getFilesDir(), LOCAL + ".part");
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
                  + REMOTE);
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
            if (written > LENGTH) throw new IllegalStateException("weight size");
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
    if (source.length() != LENGTH)
      throw new IllegalStateException("wrong weight length " + source.length());
    MessageDigest digest = MessageDigest.getInstance("SHA-256");
    try (DigestInputStream stream =
        new DigestInputStream(Files.newInputStream(source.toPath()), digest)) {
      byte[] block = new byte[524288];
      while (stream.read(block) != -1) {}
    }
    StringBuilder sha = new StringBuilder();
    for (byte b : digest.digest()) sha.append(String.format(Locale.ROOT, "%02x", b & 255));
    if (!SHA.contentEquals(sha)) throw new IllegalStateException("weight digest mismatch");
    if (!source.equals(finalFile))
      Files.move(tmp.toPath(), finalFile.toPath(), StandardCopyOption.ATOMIC_MOVE);
    return finalFile;
  }

  private static ConversationConfig config(String system) {
    // GemmaActivity와 같은 인자 순서. 탐욕적 샘플링(topK=1)으로 반복 실행 간 답변을 고정한다.
    return new ConversationConfig(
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
        false);
  }

  /** 같은 Conversation에 사용자 발화 하나를 보내고, 끝날 때까지의 시간과 답변을 돌려준다. */
  private JSONObject turn(Conversation c, String user, int limit) throws Exception {
    if (!foreground) throw new IllegalStateException("not foreground");
    long start = SystemClock.elapsedRealtime();
    StringBuffer body = new StringBuffer();
    AtomicLong first = new AtomicLong(-1);
    AtomicReference<Throwable> error = new AtomicReference<>();
    CountDownLatch done = new CountDownLatch(1);
    c.sendMessageAsync(
        user,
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
        limit,
        new ThinkingConfig(false),
        null);
    if (!done.await(180, TimeUnit.SECONDS)) {
      c.cancelProcess();
      throw new TimeoutException("generation timeout");
    }
    if (error.get() != null) throw new IllegalStateException("inference failed", error.get());
    String answer = body.toString().trim();
    return new JSONObject()
        .put("durationMs", ms(start))
        .put("firstTextMs", first.get())
        .put("chars", answer.length())
        .put("text", answer);
  }

  private void run() {
    try {
      int repeats = Math.max(1, Math.min(5, getIntent().getIntExtra("repeats", 3)));
      maxTokens = Math.max(32, Math.min(512, getIntent().getIntExtra("maxTokens", 256)));
      report
          .put("device", Build.MANUFACTURER + " " + Build.MODEL)
          .put("sdk", Build.VERSION.SDK_INT)
          .put("artifact", "com.google.ai.edge.litertlm:litertlm-android:0.20.0")
          .put("model", "gemma-4-E2B-it (" + REMOTE + " @" + REV + ")")
          .put("backendRequested", "GPU")
          .put("maxTokens", maxTokens)
          .put("repeats", repeats)
          .put(
              "scope",
              "Local-only baseline: raw synthetic text, no masking, no server, no external LLM.");
      save("starting");
      File file = model();
      long start = SystemClock.elapsedRealtime();
      save("initializing");
      Engine.Companion.setNativeMinLogSeverity(LogSeverity.WARNING);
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
              null);
      JSONObject plan;
      try (InputStream is = getAssets().open("scenarios.json")) {
        plan = new JSONObject(new String(is.readAllBytes(), StandardCharsets.UTF_8));
      }
      String system = plan.getString("system");
      JSONArray scenarios = plan.getJSONArray("scenarios");
      report.put("promptSource", plan.optString("promptSource"));
      try (Engine engine = new Engine(conf)) {
        engine.initialize();
        // 콜드 스타트: 엔진 초기화 시간. 반복 측정의 응답 시간과 분리해 기록한다.
        report.put("initializeMs", ms(start));
        save("warmup");
        try (Conversation w = engine.createConversation(config("간단히 답하세요."))) {
          report.put("warmup", turn(w, "2 더하기 2는?", 16));
        }
        JSONArray rows = new JSONArray();
        report.put("runs", rows);
        for (int k = 0; k < repeats; k++)
          for (int i = 0; i < scenarios.length(); i++) {
            JSONObject s = scenarios.getJSONObject((k + i) % scenarios.length());
            String id = s.getString("id");
            JSONObject row = new JSONObject().put("scenario", id).put("repetition", k);
            JSONArray turns = new JSONArray();
            row.put("turns", turns);
            rows.put(row);
            save("running_" + id + "_" + k);
            JSONArray users = s.getJSONArray("userTurns");
            // 시나리오마다 새 대화를 열어 앞선 반복의 맥락이 섞이지 않게 한다.
            try (Conversation c = engine.createConversation(config(system))) {
              for (int t = 0; t < users.length(); t++) {
                JSONObject one = new JSONObject().put("turn", t + 1).put("user", users.getString(t));
                one.put(
                    "thermalStatus",
                    getSystemService(PowerManager.class).getCurrentThermalStatus());
                try {
                  JSONObject r = turn(c, users.getString(t), maxTokens);
                  for (String key : new String[] {"durationMs", "firstTextMs", "chars", "text"})
                    one.put(key, r.get(key));
                  one.put("ok", true);
                } catch (Exception e) {
                  one.put("ok", false).put("error", e.toString());
                }
                turns.put(one);
                save("turn_saved");
              }
            }
          }
        save("completed");
      }
    } catch (Throwable e) {
      try {
        report.put("error", android.util.Log.getStackTraceString(e));
        save("failed");
      } catch (Exception write) {
        android.util.Log.e("ChatBaseline", "cannot persist status", write);
      }
    }
  }
}
