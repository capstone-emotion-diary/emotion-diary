package expo.modules.localidentity;

import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/** Versioned passphrase-encrypted file. The authenticated account and server are external associated data. */
public final class RecoveryCipher {
    public static final int MAX_FILE = 12 * 1024 * 1024;
    private static final byte[] MAGIC = "EDREG01".getBytes(StandardCharsets.US_ASCII);
    private static final int OVERHEAD = 7 + 16 + 12 + 16;
    private static final SecureRandom RANDOM = new SecureRandom();

    private static Cipher cipher(int mode, byte[] salt, byte[] nonce, String owner, String password)
            throws GeneralSecurityException {
        if (password.length() < 12 || password.length() > 256)
            throw new GeneralSecurityException("invalid_backup_password");
        char[] chars = password.toCharArray();
        PBEKeySpec spec = new PBEKeySpec(chars, salt, 600000, 256);
        Arrays.fill(chars, '\0');
        byte[] key = null;
        try {
            key = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(mode, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, nonce));
            cipher.updateAAD(MAGIC);
            cipher.updateAAD(owner.getBytes(StandardCharsets.UTF_8));
            return cipher;
        } finally {
            spec.clearPassword();
            if (key != null) Arrays.fill(key, (byte) 0);
        }
    }

    public static byte[] encrypt(byte[] json, String owner, String password) throws GeneralSecurityException {
        if (json.length == 0 || json.length > MAX_FILE - OVERHEAD) throw new GeneralSecurityException("invalid_backup_size");
        byte[] salt = new byte[16], nonce = new byte[12];
        RANDOM.nextBytes(salt);
        RANDOM.nextBytes(nonce);
        byte[] encrypted = cipher(Cipher.ENCRYPT_MODE, salt, nonce, owner, password).doFinal(json);
        return ByteBuffer.allocate(json.length + OVERHEAD).put(MAGIC).put(salt).put(nonce).put(encrypted).array();
    }

    public static byte[] decrypt(byte[] file, String owner, String password) throws GeneralSecurityException {
        if (file.length <= OVERHEAD || file.length > MAX_FILE ||
                !Arrays.equals(MAGIC, Arrays.copyOf(file, MAGIC.length))) throw new GeneralSecurityException("invalid_backup_file");
        ByteBuffer input = ByteBuffer.wrap(file);
        input.position(MAGIC.length);
        byte[] salt = new byte[16], nonce = new byte[12];
        input.get(salt).get(nonce);
        return cipher(Cipher.DECRYPT_MODE, salt, nonce, owner, password).doFinal(file, input.position(), input.remaining());
    }
}
