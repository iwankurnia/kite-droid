package org.kitedroid.probe;

import java.io.ByteArrayInputStream;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.Base64;
import javax.net.ssl.TrustManagerFactory;
import javax.net.ssl.X509TrustManager;

/** Does this Android trust the authority given, in base64? For tests/runtime/test_network.py. */
public final class Trusts {
    private Trusts() {}

    public static void main(String[] args) throws GeneralSecurityException {
        X509Certificate authority = (X509Certificate) CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(Base64.getDecoder().decode(args[0])));
        TrustManagerFactory factory =
                TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        factory.init((KeyStore) null);
        try {
            ((X509TrustManager) factory.getTrustManagers()[0])
                    .checkServerTrusted(new X509Certificate[] {authority}, "RSA");
            System.out.println("kite-droid: trusted");
        } catch (java.security.cert.CertificateException refused) {
            System.out.println("kite-droid: refused: " + refused.getMessage());
        }
        System.exit(0);
    }
}
