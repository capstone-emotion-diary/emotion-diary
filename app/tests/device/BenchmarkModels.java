package com.capstone.emotiondiary.benchmark;

import android.app.Activity;
import android.app.Instrumentation;
import android.os.Bundle;
import android.util.Base64;
import org.json.JSONObject;
import java.io.*;
import java.net.URL;
import java.security.*;
import java.security.cert.CertificateFactory;
import java.util.*;
import javax.net.ssl.*;

/** Built only into the dedicated S26 test APK. Each public or private fixture is
 * streamed from the operator's adb-reversed HTTPS endpoint to app-private storage. */
public final class BenchmarkModels extends Instrumentation {
    private static final String TARGET = "com.capstone.emotiondiary.benchmark";
    private Bundle args;

    @Override public void onCreate(Bundle input) {
        super.onCreate(input);
        args = input;
        start();
    }

    private static String copyAndHash(InputStream in, OutputStream out) throws Exception {
        MessageDigest digest = MessageDigest.getInstance("SHA-256");
        byte[] buffer = new byte[1024 * 1024];
        int n;
        while ((n = in.read(buffer)) != -1) {
            if (out != null) out.write(buffer, 0, n);
            digest.update(buffer, 0, n);
        }
        StringBuilder hex = new StringBuilder(64);
        for (byte b : digest.digest()) hex.append(String.format(Locale.ROOT, "%02x", b & 255));
        return hex.toString();
    }

    private void install(SSLSocketFactory tls, String group, String name, String sha) throws Exception {
        File dir = new File(getTargetContext().getFilesDir(), group);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("model_directory_failed");
        File target = new File(dir, name);
        if (target.isFile()) {
            try (InputStream in = new FileInputStream(target)) {
                if (copyAndHash(in, null).equals(sha)) return;
            }
        }
        File pending = File.createTempFile("bench", ".part", dir);
        HttpsURLConnection conn = (HttpsURLConnection) new URL("https://127.0.0.1:18765/" + name).openConnection();
        conn.setSSLSocketFactory(tls);
        conn.setInstanceFollowRedirects(false);
        conn.setRequestProperty("Authorization", "Bearer " + args.getString("transferToken"));
        conn.setConnectTimeout(25000);
        conn.setReadTimeout(90000);
        try {
            if (conn.getResponseCode() != 200) throw new IOException("fixture_download_failed: " + name);
            try (InputStream in = conn.getInputStream(); OutputStream out = new FileOutputStream(pending)) {
                if (!copyAndHash(in, out).equals(sha)) throw new IOException("fixture_checksum_mismatch: " + name);
            }
            if (!pending.renameTo(target)) throw new IOException("fixture_install_failed: " + name);
        } finally {
            conn.disconnect();
            if (pending.isFile() && !pending.delete()) pending.deleteOnExit();
        }
    }

    @Override public void onStart() {
        int result = Activity.RESULT_CANCELED;
        Bundle status = new Bundle();
        try {
            if (!TARGET.equals(getTargetContext().getPackageName())) throw new IOException("unexpected_target");
            byte[] certificate = Base64.decode(args.getString("serverCertificate"), Base64.DEFAULT);
            KeyStore keys = KeyStore.getInstance(KeyStore.getDefaultType());
            keys.load(null, null);
            keys.setCertificateEntry("local-benchmark",
                CertificateFactory.getInstance("X.509").generateCertificate(new ByteArrayInputStream(certificate)));
            TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
            trust.init(keys);
            SSLContext context = SSLContext.getInstance("TLS");
            context.init(null, trust.getTrustManagers(), null);
            SSLSocketFactory tls = context.getSocketFactory();
            install(tls, "identity-models", "e5-normalizer.model", "8e88d1706d31c2dd4f365c00a61a4c17313ce7670383d701de409dff292f585b");
            install(tls, "identity-models", "e5-tokenizer.model", "8b09d3044a31c952b0c1344ceb7e96fb7bb5361e218f64ae6d19cd49e0f87f8b");
            install(tls, "identity-models", "e5.onnx", "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665");
            install(tls, "identity-models", "qwen.gguf", "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5");
            if (args.getString("includeGeneralization", "false").equals("true")) {
                try (InputStream input = getTargetContext().getAssets().open("generalization-assets.json");
                     Scanner text = new Scanner(input, "UTF-8").useDelimiter("\\A")) {
                    JSONObject hashes = new JSONObject(text.next()).getJSONObject("files");
                    for (String name : new String[]{"classifier.onnx", "classifier-tokenizer.json", "cleaner.gguf",
                                                     "cleaner-adapter.gguf", "cleaner-instruction.txt"}) {
                        install(tls, "generalization-models", name, hashes.getString(name));
                    }
                }
            }
            status.putString("stream", "BENCH_FIXTURES_VERIFIED");
            result = Activity.RESULT_OK;
        } catch (Exception e) {
            status.putString("stream", "Fixture provisioning failed: " + e.getMessage());
        }
        finish(result, status);
    }
}
