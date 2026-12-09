import com.android.apksig.ApkSigner;
import com.android.apksig.ApkVerifier;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.PrivateKey;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.List;

/** Uses stdin credentials and prints only public verification data. */
public class SafeSign {
    private static final String EXPECTED = System.getenv("EXPECTED_CERT_SHA256");

    private static String fingerprint(X509Certificate cert) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(cert.getEncoded()));
    }

    private static void verify(Path apk) throws Exception {
        var result = new ApkVerifier.Builder(apk.toFile()).setMinCheckedPlatformVersion(26).build().verify();
        if (!result.isVerified() || !result.isVerifiedUsingV2Scheme() || !result.isVerifiedUsingV3Scheme()
                || result.getSignerCertificates().size() != 1
                || (EXPECTED != null && !fingerprint(result.getSignerCertificates().get(0)).equals(EXPECTED))) {
            throw new IllegalStateException("APK verification failed");
        }
        System.out.println("{\"verified\":true,\"certificate_sha256\":\"" + fingerprint(result.getSignerCertificates().get(0))
                + "\",\"v1\":" + result.isVerifiedUsingV1Scheme()
                + ",\"v2\":" + result.isVerifiedUsingV2Scheme()
                + ",\"v3\":" + result.isVerifiedUsingV3Scheme()
                + ",\"warning_count\":" + result.getWarnings().size() + "}");
    }

    public static void main(String[] args) {
        char[] storePassword = null;
        char[] keyPassword = null;
        try {
            if (args[0].equals("verify")) {
                verify(Path.of(args[1]));
                return;
            }
            if (!args[0].equals("sign") || args.length < 4 || args.length % 2 != 0) throw new IllegalArgumentException();
            Path keystore = Path.of(args[1]);
            var input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
            String alias = input.readLine();
            storePassword = input.readLine().toCharArray();
            keyPassword = input.readLine().toCharArray();
            KeyStore store = KeyStore.getInstance(keystore.toFile(), storePassword);
            PrivateKey key = (PrivateKey) store.getKey(alias, keyPassword);
            X509Certificate certificate = (X509Certificate) store.getCertificate(alias);
            certificate.checkValidity();
            if (EXPECTED != null && !fingerprint(certificate).equals(EXPECTED)) throw new IllegalStateException();
            var chain = Arrays.stream(store.getCertificateChain(alias)).map(c -> (X509Certificate) c).toList();
            var config = new ApkSigner.SignerConfig.Builder("REPACK", key, chain).build();
            for (int i = 2; i < args.length; i += 2) {
                Path source = Path.of(args[i]);
                Path target = Path.of(args[i + 1]);
                if (Files.exists(target)) throw new IllegalStateException();
                new ApkSigner.Builder(List.of(config)).setInputApk(source.toFile()).setOutputApk(target.toFile())
                        .setMinSdkVersion(26).setV1SigningEnabled(true).setV2SigningEnabled(true)
                        .setV3SigningEnabled(true).setV4SigningEnabled(false)
                        .setOtherSignersSignaturesPreserved(false).setCreatedBy("authorized local repack")
                        .build().sign();
                verify(target);
            }
        } catch (Exception ignored) {
            System.err.println("Signing/verification failed; sensitive exception details suppressed.");
            System.exit(1);
        } finally {
            if (storePassword != null) Arrays.fill(storePassword, '\0');
            if (keyPassword != null) Arrays.fill(keyPassword, '\0');
        }
    }
}
