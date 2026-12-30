import com.android.apksig.ApkSigner;
import com.android.apksig.KeyConfig;
import java.io.File;
import java.io.FileInputStream;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.List;

/** Signs a test app with a key that build.py made a moment ago: {@code Sign KEYSTORE PASSWORD IN OUT}. */
public final class Sign {
    private Sign() {}

    public static void main(String[] args) throws Exception {
        KeyStore keys = KeyStore.getInstance("PKCS12");
        char[] password = args[1].toCharArray();
        try (FileInputStream file = new FileInputStream(args[0])) {
            keys.load(file, password);
        }
        String alias = keys.aliases().nextElement();
        ApkSigner.SignerConfig signer = new ApkSigner.SignerConfig.Builder(
                "test",
                new KeyConfig.Jca((PrivateKey) keys.getKey(alias, password)),
                List.of((X509Certificate) keys.getCertificate(alias)))
                .build();
        new ApkSigner.Builder(List.of(signer))
                .setInputApk(new File(args[2]))
                .setOutputApk(new File(args[3]))
                .setV4SigningEnabled(false)
                .build()
                .sign();
    }
}
