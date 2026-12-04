package expo.modules.localidentity;

import static org.junit.Assert.*;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import org.junit.Test;

public class RecoveryCipherTest {
    @Test public void checksAccountPasswordAndFileIntegrity() throws Exception {
        byte[] data = "synthetic local name".getBytes(StandardCharsets.UTF_8);
        String owner = "[account-a,auth-origin,ai-origin]", password = "synthetic passphrase";
        byte[] encrypted = RecoveryCipher.encrypt(data, owner, password);
        assertArrayEquals(data, RecoveryCipher.decrypt(encrypted, owner, password));
        assertFalse(new String(encrypted, StandardCharsets.ISO_8859_1).contains("synthetic local name"));
        assertThrows(GeneralSecurityException.class, () -> RecoveryCipher.decrypt(encrypted, "another-account", password));
        assertThrows(GeneralSecurityException.class, () -> RecoveryCipher.decrypt(encrypted, owner, "another-passphrase"));
        encrypted[encrypted.length-1] ^= 1;
        assertThrows(GeneralSecurityException.class, () -> RecoveryCipher.decrypt(encrypted, owner, password));
    }
}
