package org.emotiondiary.maskbench;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.os.Bundle;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.AtomicFile;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONObject;

public final class KoreanJudge extends Instrumentation {
  private static native long load(byte[] basePath);

  private static native void adapter(byte[] adapterPath, boolean on);

  private static native byte[] judge(byte[] text, byte[] grammar, int[] ids);

  private static final String ADAPTER_SHA =
      "2c1d63a1496669c9c903752c49381312185c9741defbf531c6d6ab53a8cd3dac";
  private final JSONObject report = new JSONObject();
  private Bundle options;

  @Override
  public void onCreate(Bundle args) {
    super.onCreate(args);
    options = args;
    start();
  }

  private static byte[] utf(String text) {
    return text.getBytes(StandardCharsets.UTF_8);
  }

  private static long now() {
    return SystemClock.elapsedRealtime();
  }

  private void save(String state) throws Exception {
    report.put("state", state).put("updatedEpochMs", System.currentTimeMillis());
    AtomicFile file =
        new AtomicFile(new File(getTargetContext().getFilesDir(), "ko-gemma-report.json"));
    FileOutputStream stream = file.startWrite();
    try {
      stream.write(utf(report.toString()));
      file.finishWrite(stream);
    } catch (Exception e) {
      file.failWrite(stream);
      throw e;
    }
  }

  private void sample(JSONObject f, boolean enabled, int pass, boolean warmup, JSONArray samples)
      throws Exception {
    JSONObject row =
        new JSONObject()
            .put("case", f.getString("case"))
            .put("adapter", enabled)
            .put("pass", pass)
            .put("warmup", warmup);
    samples.put(row);
    save("judging");
    JSONArray arr = f.getJSONArray("ids");
    int[] ids = new int[arr.length()];
    for (int i = 0; i < ids.length; i++) ids[i] = arr.getInt(i);
    row.put("inputTokens", ids.length)
        .put(
            "thermal",
            getTargetContext().getSystemService(PowerManager.class).getCurrentThermalStatus());
    long begin = now();
    try {
      String result =
          new String(
              judge(utf(f.getString("text")), utf(f.getString("grammar")), ids),
              StandardCharsets.UTF_8);
      int split = result.indexOf('\n');
      if (split != 16) throw new IllegalStateException("invalid native result header");
      row.put("response", result.substring(split + 1))
          .put("prefillLogitFingerprint", result.substring(0, split))
          .put("ok", true);
    } catch (Exception e) {
      row.put("ok", false).put("error", e.toString());
    }
    row.put("judgeMs", now() - begin);
    save("sample_saved");
  }

  @Override
  public void onStart() {
    Bundle result = new Bundle();
    int code = Activity.RESULT_CANCELED;
    try {
      Context c = getTargetContext();
      report
          .put("model", android.os.Build.MODEL)
          .put("baseSha256", Bench.modelSha)
          .put("adapterSha256", ADAPTER_SHA)
          .put("scale", 1.0)
          .put(
              "scope",
              "Original-ID grammar; same local base and GPU, paired LoRA disabled/enabled.");
      File base = Bench.model(c);
      save("staging");
      if (!base.isFile())
        VerifiedDownload.fetch(
            c,
            s -> {
              try {
                report.put("progress", s);
                save("staging");
              } catch (Exception e) {
                throw new RuntimeException(e);
              }
            });
      if (base.length() != Bench.size
          || !Bench.modelSha.equals(Bench.streamDigest(new FileInputStream(base), null)))
        throw new IllegalStateException("base digest mismatch");
      File delta = new File(c.getFilesDir(), "ko-lora.gguf");
      String hash;
      try (FileOutputStream os = new FileOutputStream(delta)) {
        hash = Bench.streamDigest(c.getAssets().open("ko-lora.gguf"), os);
      }
      if (!ADAPTER_SHA.equals(hash)) throw new IllegalStateException("adapter digest mismatch");
      if ("true".equals(options.getString("stageOnly"))) {
        save("staged");
        result.putString("stream", "Model and adapter verified");
        finish(Activity.RESULT_OK, result);
        return;
      }
      System.loadLibrary("local_identity");
      System.loadLibrary("korean_judge");
      long start = now();
      save("loading");
      report.put("gpuWeightBytes", load(utf(base.getAbsolutePath()))).put("loadMs", now() - start);
      JSONObject fixtures =
          new JSONObject(
              new String(Bench.read(c.getAssets().open("fixtures.json")), StandardCharsets.UTF_8));
      JSONArray samples = new JSONArray();
      report.put("samples", samples);
      JSONArray cases = fixtures.getJSONArray("requests");
      byte[] path = utf(delta.getAbsolutePath());
      boolean[] order = {false, true};
      for (boolean on : order) {
        long attach = now();
        adapter(path, on);
        report.put(on ? "adapterAttachMs" : "baseSetupMs", now() - attach);
        sample(fixtures.getJSONObject("warmup"), on, 0, true, samples);
      }
      int repeats = Math.max(1, Math.min(3, Integer.parseInt(options.getString("repeats", "1"))));
      for (int pass = 0; pass < repeats; pass++)
        for (int i = 0; i < cases.length(); i++) {
          for (int variant = 0; variant < 2; variant++) {
            boolean on = (pass + i + variant) % 2 == 1;
            adapter(path, on);
            sample(cases.getJSONObject(i), on, pass, false, samples);
          }
        }
      save("completed");
      code = Activity.RESULT_OK;
    } catch (Throwable e) {
      try {
        report.put("error", android.util.Log.getStackTraceString(e));
        save("failed");
      } catch (Exception write) {
        result.putString("saveError", write.toString());
      }
    }
    result.putString("stream", report.optString("state") + " " + report.optString("error"));
    finish(code, result);
  }
}
