package org.emotiondiary.studentbench;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import ai.onnxruntime.*;
import java.io.*;
import java.nio.FloatBuffer;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.json.*;

public final class Runner extends Instrumentation {
    private static final String[] MODES = {"fp32", "int8"};

    @Override public void onCreate(Bundle args) { super.onCreate(args); start(); }

    private byte[] read(String name) throws IOException {
        try (InputStream in = getTargetContext().getAssets().open(name);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            for (int n; (n = in.read(buffer)) != -1;) out.write(buffer, 0, n);
            return out.toByteArray();
        }
    }

    private static final class Item {
        final FloatBuffer matrix;
        final long[] shape;
        final JSONObject refs;
        Item(JSONObject row) throws JSONException {
            JSONArray features = row.getJSONArray("features");
            int columns = features.getJSONArray(0).length();
            shape = new long[]{features.length(), columns};
            float[] data = new float[features.length() * columns];
            for (int i = 0; i < features.length(); i++) {
                JSONArray values = features.getJSONArray(i);
                for (int j = 0; j < columns; j++) data[i * columns + j] = (float) values.getDouble(j);
            }
            matrix = FloatBuffer.wrap(data);
            refs = row.getJSONObject("reference");
        }
    }

    private static int score(OrtEnvironment env, OrtSession session, Item item) throws OrtException {
        try (OnnxTensor input = OnnxTensor.createTensor(env, item.matrix.duplicate(), item.shape);
             OrtSession.Result result = session.run(Collections.singletonMap("features", input))) {
            float[] logits = (float[]) result.get(0).getValue();
            int best = 0;
            for (int i = 1; i < logits.length; i++) if (logits[i] > logits[best]) best = i;
            return best;
        }
    }

    @Override public void onStart() {
        JSONObject report = new JSONObject();
        Bundle response = new Bundle();
        try (OrtEnvironment env = OrtEnvironment.getEnvironment();
             OrtSession.SessionOptions opts = new OrtSession.SessionOptions()) {
            opts.setIntraOpNumThreads(1);
            opts.setInterOpNumThreads(1);
            JSONArray raw = new JSONArray(new String(read("rows.json"), StandardCharsets.UTF_8));
            ArrayList<Item> items = new ArrayList<>();
            for (int i = 0; i < raw.length(); i++) items.add(new Item(raw.getJSONObject(i)));
            JSONArray passes = new JSONArray();
            report.put("device", Build.MODEL).put("sdk", Build.VERSION.SDK_INT)
                  .put("onnxruntime", env.getVersion()).put("mentions", items.size())
                  .put("scope", "one ARM CPU thread, precomputed candidate features; includes tensor and result allocation")
                  .put("passes", passes);
            try (OrtSession fp = env.createSession(read("fp32.onnx"), opts);
                 OrtSession quant = env.createSession(read("int8.onnx"), opts)) {
                for (int pass = 0; pass <= 10; pass++) {
                    for (int i = 0; i < 2; i++) {
                        int k = (pass + i) % 2;
                        String mode = MODES[k];
                        OrtSession session = (k == 0) ? fp : quant;
                        int agrees = 0;
                        long start = SystemClock.elapsedRealtimeNanos();
                        for (Item item : items) if (score(env, session, item) == item.refs.getInt(mode)) agrees++;
                        double ms = (SystemClock.elapsedRealtimeNanos() - start) / 1e6;
                        passes.put(new JSONObject().put("pass", pass).put("warmup", pass == 0)
                                  .put("mode", mode).put("pcAgreements", agrees).put("millisecondsFor33", ms));
                    }
                }
            }
            report.put("status", "complete");
        } catch (Exception e) {
            try { report.put("status", "failed").put("error", e.toString()); } catch (JSONException ignored) {}
        }
        try (FileOutputStream out = getTargetContext().openFileOutput("report.json", Context.MODE_PRIVATE)) {
            out.write(report.toString().getBytes(StandardCharsets.UTF_8));
            response.putString("status", report.optString("status"));
        } catch (IOException e) { response.putString("error", e.toString()); }
        finish("complete".equals(report.optString("status")) ? Activity.RESULT_OK : Activity.RESULT_CANCELED, response);
    }
}
