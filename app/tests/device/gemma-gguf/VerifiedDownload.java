package org.emotiondiary.maskbench;

import android.content.Context;
import java.io.*;
import java.net.*;

final class VerifiedDownload {
  // Pinned publisher artifact, verified byte-for-byte before native initialization.
  static final String SOURCE =
      "https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf/resolve/675cff42a74c774d6cb76f76d8eacb49b48c9b93/gemma-4-E2B_q4_0-it.gguf";

  static void fetch(Context ctx, Bench.Status progress) throws Exception {
    File partial = new File(ctx.getFilesDir(), "model.part");
    long start = partial.length();
    if (start > Bench.size) throw new IOException("Unexpected partial file length");
    if (ctx.getFilesDir().getUsableSpace() < Bench.size - start + 80_000_000L)
      throw new IOException("Insufficient storage");
    if (start < Bench.size) {
      URL url = new URL(SOURCE);
      boolean downloaded = false;
      for (int redirects = 0; redirects < 8; redirects++) {
        if (!"https".equals(url.getProtocol())) throw new IOException("TLS required");
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        connection.setConnectTimeout(25_000);
        connection.setReadTimeout(60_000);
        connection.setInstanceFollowRedirects(false);
        connection.setRequestProperty("User-Agent", "EmotionDiaryGemmaBenchmark/1.0");
        if (start > 0) connection.setRequestProperty("Range", "bytes=" + start + "-");
        try {
          int code = connection.getResponseCode();
          if (code >= 300 && code < 400) {
            String location = connection.getHeaderField("Location");
            if (location == null) throw new IOException("Missing redirect");
            url = new URL(url, location);
            continue;
          }
          if (code != 200 && code != 206) throw new IOException("Model download HTTP " + code);
          if (code == 206
              && !(connection.getHeaderField("Content-Range") + "")
                  .startsWith("bytes " + start + "-"))
            throw new IOException("Incorrect download range");
          boolean append = code == 206 && start > 0;
          long total = append ? start : 0;
          progress.show("Downloading model: " + total / 1_000_000 + " / 3350 MB");
          long next = total + 25_000_000;
          try (InputStream in = connection.getInputStream();
              FileOutputStream out = new FileOutputStream(partial, append)) {
            byte[] buffer = new byte[1024 * 1024];
            int n;
            while ((n = in.read(buffer)) != -1) {
              total += n;
              if (total > Bench.size) throw new IOException("Unexpected download size");
              out.write(buffer, 0, n);
              if (total >= next) {
                progress.show("Downloaded " + total / 1_000_000 + " / 3350 MB");
                next = total + 25_000_000;
              }
            }
          }
          if (total != Bench.size)
            throw new EOFException("Incomplete transfer. Tap download to resume.");
          downloaded = true;
          break;
        } finally {
          connection.disconnect();
        }
      }
      if (!downloaded) throw new IOException("Too many redirects");
    }
    progress.show("Verifying official SHA-256");
    if (!Bench.modelSha.equals(Bench.streamDigest(new FileInputStream(partial), null))) {
      if (!partial.delete()) throw new IOException("Checksum mismatch; remove app data");
      throw new IOException("Checksum mismatch; retry download");
    }
    if (!partial.renameTo(Bench.model(ctx))) throw new IOException("Cannot install verified model");
  }
}
