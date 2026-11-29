package io.github.mingbujianjinzhuang.copilotmonitor;

import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import org.json.JSONArray;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class RememberedLogin {
    private static final String ALIAS = "copilot-monitor-remembered-login";
    private static final String VALUE = "remembered_login";
    private static final String CIPHER = "AES/GCM/NoPadding";
    private final SharedPreferences preferences;

    RememberedLogin(SharedPreferences preferences) {
        this.preferences = preferences;
    }

    boolean isSaved() {
        return preferences.contains(VALUE);
    }

    void save(String address, String account, String token) throws Exception {
        KeyStore store = keyStore();
        SecretKey key = (SecretKey) store.getKey(ALIAS, null);
        if (key == null) {
            KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(ALIAS,
                    KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setKeySize(256)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .build());
            key = generator.generateKey();
        }

        Cipher cipher = Cipher.getInstance(CIPHER);
        cipher.init(Cipher.ENCRYPT_MODE, key);
        cipher.updateAAD(address.getBytes(StandardCharsets.UTF_8));
        byte[] data = new JSONArray().put(account).put(token).toString().getBytes(StandardCharsets.UTF_8);
        String encrypted = encode(cipher.getIV()) + "." + encode(cipher.doFinal(data));
        if (!preferences.edit().putString(VALUE, encrypted).commit()) {
            throw new IllegalStateException("Could not store encrypted login");
        }
    }

    JSONArray read(String address) throws Exception {
        String[] parts = preferences.getString(VALUE, "").split("\\.", 2);
        if (parts.length != 2) throw new IllegalStateException("Invalid encrypted login");
        SecretKey key = (SecretKey) keyStore().getKey(ALIAS, null);
        Cipher cipher = Cipher.getInstance(CIPHER);
        cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
        cipher.updateAAD(address.getBytes(StandardCharsets.UTF_8));
        byte[] data = cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP));
        return new JSONArray(new String(data, StandardCharsets.UTF_8));
    }

    boolean forget() {
        return preferences.edit().remove(VALUE).commit();
    }

    private static KeyStore keyStore() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        return store;
    }

    private static String encode(byte[] bytes) {
        return Base64.encodeToString(bytes, Base64.NO_WRAP);
    }
}
