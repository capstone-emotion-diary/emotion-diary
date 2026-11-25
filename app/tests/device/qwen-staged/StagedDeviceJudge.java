package org.emotiondiary.maskbench;

import android.os.SystemClock;
import expo.modules.localidentity.QwenRuntime;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Fixture-only adapter for the native Qwen judge. No user input or network. */
final class StagedDeviceJudge {
    static String run(QwenRuntime model, JSONObject req, JSONObject row) throws JSONException {
        String system = req.getString("system");
        if (req.has("short")) {
            JSONObject first = req.getJSONObject("short");
            String prompt = first.getString("prompt");
            long start = SystemClock.elapsedRealtimeNanos();
            try {
                String output = model.judge(system, prompt, first.getString("grammar"));
                JSONObject answer = new JSONObject(output);
                boolean retry = unresolvedOrInvalid(answer, new JSONObject(prompt));
                if (!retry) {
                    JSONArray ds = answer.getJSONArray("decisions");
                    JSONObject ids = first.getJSONObject("handles");
                    for (int i = 0; i < ds.length(); i++) {
                        JSONObject d = ds.getJSONObject(i);
                        if (d.getString("action").equals("link_existing"))
                            d.put("target", ids.getString(d.getString("target")));
                    }
                    row.put("route", "short");
                    return answer.toString();
                }
            } catch (JSONException invalid) {
                // The full form is still validated against its original candidate list.
            } catch (RuntimeException truncated) {
                if (!"identity_output_truncated".equals(truncated.getMessage())) throw truncated;
            } finally {
                row.put("shortMs", (SystemClock.elapsedRealtimeNanos() - start) / 1e6);
            }
            row.put("route", "short_then_original");
        } else {
            row.put("route", "original");
        }
        String full = model.judge(system, req.getString("prompt"), req.getString("grammar"));
        unresolvedOrInvalid(new JSONObject(full), new JSONObject(req.getString("prompt")));
        return full;
    }

    static boolean unresolvedOrInvalid(JSONObject answer, JSONObject bundle) throws JSONException {
        JSONArray ds = answer.getJSONArray("decisions");
        JSONArray ms = bundle.getJSONArray("mentions");
        JSONArray people = bundle.getJSONArray("people");
        String text = bundle.getString("text");
        if (answer.length() != 1 || ds.length() != ms.length()) throw new JSONException("coverage");
        boolean unresolved = false;
        for (int i = 0; i < ms.length(); i++) {
            JSONObject m = ms.getJSONObject(i), d = ds.getJSONObject(i);
            if (d.length() != 4 || !d.getString("mention_id").equals(m.getString("mention_id")))
                throw new JSONException("mention");
            String target = d.getString("target"), action = d.getString("action"), evidence = d.getString("evidence");
            if (!text.contains(evidence) || evidence.codePointCount(0, evidence.length()) > 160)
                throw new JSONException("evidence");
            boolean allowed = false;
            if ("link_existing".equals(action)) {
                JSONArray candidates = m.getJSONArray("candidates");
                for (int j = 0; j < candidates.length(); j++) {
                    String ref = candidates.getJSONArray(j).getString(1);
                    allowed |= target.equals(people.getJSONArray(Integer.parseInt(ref.substring(1))-1).getString(0));
                }
            } else if ("link_mention".equals(action)) {
                for (int j = 0; j < i; j++) {
                    JSONObject prev = ms.getJSONObject(j);
                    allowed |= prev.getString("type").equals(m.getString("type"))
                        && target.equals(prev.getString("mention_id"));
                }
            } else if ("create_new".equals(action) || "unresolved".equals(action)) {
                allowed = target.isEmpty();
            }
            if (!allowed) throw new JSONException("target");
            unresolved |= "unresolved".equals(action) || evidence.isEmpty() || m.optBoolean("alias_overflow");
        }
        return unresolved;
    }
}
