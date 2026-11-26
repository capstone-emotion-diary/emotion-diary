package org.emotiondiary.identitybench;

import org.json.JSONArray;
import org.json.JSONObject;

public final class IdentityOutput {
  private IdentityOutput() {}

  // Validate only the known types, source evidence and allowed same-mention targets.
  // The offline evaluator also runs the project's full domain validator before scoring.
  public static boolean validateDecision(String text, JSONObject bundle) throws Exception {
    if (text == null || text.length() > 64000) throw new IllegalArgumentException("output_budget");
    org.json.JSONTokener tok = new org.json.JSONTokener(text);
    Object value = tok.nextValue();
    if (!(value instanceof JSONObject) || tok.nextClean() != 0)
      throw new IllegalArgumentException("invalid_json");
    JSONObject root = (JSONObject) value;
    JSONArray ds = root.getJSONArray("decisions"), ms = bundle.getJSONArray("mentions");
    if (root.length() != 1 || ds.length() != ms.length())
      throw new IllegalArgumentException("coverage");
    boolean hold = false;
    String source = bundle.getString("text");
    for (int i = 0; i < ds.length(); i++) {
      JSONObject d = ds.getJSONObject(i), m = ms.getJSONObject(i);
      if (d.length() != 4
          || !(d.get("mention_id") instanceof String)
          || !(d.get("target") instanceof String)
          || !(d.get("action") instanceof String)
          || !(d.get("evidence") instanceof String)
          || !m.getString("mention_id").equals(d.getString("mention_id")))
        throw new IllegalArgumentException("decision");
      String target = d.getString("target"),
          evidence = d.getString("evidence"),
          action = d.getString("action");
      if (!source.contains(evidence) || evidence.codePointCount(0, evidence.length()) > 160)
        throw new IllegalArgumentException("evidence");
      boolean ok = false;
      if ("link_existing".equals(action)) {
        JSONArray candidates = m.getJSONArray("candidates"), people = bundle.getJSONArray("people");
        for (int j = 0; j < candidates.length(); j++) {
          int pos = Integer.parseInt(candidates.getJSONArray(j).getString(1).substring(1)) - 1;
          ok |= target.equals(people.getJSONArray(pos).getString(0));
        }
      } else if ("link_mention".equals(action)) {
        for (int j = 0; j < i; j++) {
          JSONObject prev = ms.getJSONObject(j);
          ok |=
              target.equals(prev.getString("mention_id"))
                  && m.getString("type").equals(prev.getString("type"));
        }
      } else if ("create_new".equals(action) || "unresolved".equals(action)) {
        ok = target.isEmpty();
      }
      if (!ok) throw new IllegalArgumentException("target");
      hold |= "unresolved".equals(action) || evidence.isEmpty() || m.optBoolean("alias_overflow");
    }
    return hold;
  }
}
