package org.emotiondiary.maskbench;

import android.content.Context;
import java.io.*;
import java.security.MessageDigest;

final class Bench {
  static final long size = 3349516256L;
  static final String modelSha = "fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634";

  static File model(Context ctx) {
    return new File(ctx.getFilesDir(), "gemma-q4.gguf");
  }

  interface Status {
    void show(String text);
  }

  private static final char[] hex = "0123456789abcdef".toCharArray();

  static String hex(byte[] digest) {
    StringBuilder out = new StringBuilder(digest.length * 2);
    for (byte b : digest) out.append(hex[(b & 255) >> 4]).append(hex[b & 15]);
    return out.toString();
  }

  static byte[] read(InputStream stream) throws IOException {
    try (InputStream in = stream;
        ByteArrayOutputStream out = new ByteArrayOutputStream()) {
      byte[] buf = new byte[8192];
      int n;
      while ((n = in.read(buf)) != -1) out.write(buf, 0, n);
      return out.toByteArray();
    }
  }

  static String streamDigest(InputStream raw, OutputStream out) throws Exception {
    MessageDigest digest = MessageDigest.getInstance("SHA-256");
    byte[] buffer = new byte[1024 * 1024];
    int n;
    try (InputStream in = raw) {
      while ((n = in.read(buffer)) != -1) {
        digest.update(buffer, 0, n);
        if (out != null) out.write(buffer, 0, n);
      }
    }
    return hex(digest.digest());
  }
}
