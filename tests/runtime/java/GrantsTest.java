package org.kitedroid.services;

import android.content.Context;
import android.content.pm.PermissionInfo;
import java.util.Map;
import java.util.Set;

/** The rules of {@link Grants}, one by one, and Android's own list that they go by. */
public final class GrantsTest {
    private static final int NORMAL = PermissionInfo.PROTECTION_NORMAL;
    private static final int DANGEROUS = PermissionInfo.PROTECTION_DANGEROUS;
    private static final int SIGNATURE = PermissionInfo.PROTECTION_SIGNATURE;

    public void testNothingThatWasNotAskedFor() {
        Grants grants = grants(Set.of(), Map.of("own", SIGNATURE), Map.of("normal", NORMAL));
        assert !grants.holds("normal");
        assert !grants.holds("own");
        assert !grants.holds("nobody.has.heard.of.this");
        assert !grants.holds(null);
    }

    public void testNothingThatNobodyDeclares() {
        Grants grants = grants(Set.of("nobody.has.heard.of.this"), Map.of(), Map.of());
        assert !grants.holds("nobody.has.heard.of.this");
    }

    public void testAndroidsNormalOnesAndNoOthers() {
        Map<String, Integer> android = Map.of(
                "normal", NORMAL,
                "instant", NORMAL | PermissionInfo.PROTECTION_FLAG_INSTANT,
                "switched.on.in.settings", NORMAL | PermissionInfo.PROTECTION_FLAG_APPOP,
                "dangerous", DANGEROUS,
                "signature", SIGNATURE,
                "privileged", SIGNATURE | PermissionInfo.PROTECTION_FLAG_PRIVILEGED);
        Grants grants = grants(android.keySet(), Map.of(), android);
        for (String held : new String[] {"normal", "instant"}) {
            assert grants.holds(held) : held;
        }
        String[] not = {"switched.on.in.settings", "dangerous", "signature", "privileged"};
        for (String refused : not) {
            assert !grants.holds(refused) : refused;
        }
    }

    public void testTheAppsOwnAsOnAPhone() {
        Map<String, Integer> own = Map.of("normal", NORMAL, "signature", SIGNATURE, "dangerous", DANGEROUS);
        Grants grants = grants(own.keySet(), own, Map.of());
        assert grants.holds("normal");
        assert grants.holds("signature");
        assert !grants.holds("dangerous");
    }

    /** A package may declare any name, Android's too: that gives it nothing. */
    public void testAnAppCannotRedeclareOneOfAndroids() {
        String name = "android.permission.X";
        Grants grants = grants(Set.of(name), Map.of(name, NORMAL), Map.of(name, SIGNATURE));
        assert !grants.holds(name);
    }

    public void testWhatAnAppIsToldBeforeItAsks() {
        Map<String, Integer> android =
                Map.of("normal", NORMAL, "dangerous", DANGEROUS, "signature", SIGNATURE);
        Grants grants = grants(android.keySet(), Map.of(), android);
        state(Context.PERMISSION_REQUEST_STATE_GRANTED, grants, "normal");
        state(Context.PERMISSION_REQUEST_STATE_REQUESTABLE, grants, "dangerous");
        state(Context.PERMISSION_REQUEST_STATE_UNREQUESTABLE, grants, "signature");
        state(Context.PERMISSION_REQUEST_STATE_UNREQUESTABLE, grants, "nobody.has.heard.of.this");
        Grants silent = grants(Set.of(), Map.of(), android);
        state(Context.PERMISSION_REQUEST_STATE_UNREQUESTABLE, silent, "dangerous");
    }

    /** What the person's folders give, and only of what the app asks for. */
    public void testTheSharedFoldersGiveTheirPermissions() {
        String media = "android.permission.READ_MEDIA_";
        String all = "android.permission.MANAGE_EXTERNAL_STORAGE";
        String where = "android.permission.ACCESS_MEDIA_LOCATION";
        Set<String> asked = Set.of(media + "IMAGES", media + "AUDIO", all, where);
        Map<String, Integer> android = Map.of(media + "IMAGES", DANGEROUS, media + "AUDIO", DANGEROUS,
                all, SIGNATURE | PermissionInfo.PROTECTION_FLAG_APPOP, where, DANGEROUS);
        assert Grants.sharedBy(null).isEmpty();
        Grants music = new Grants(asked, Map.of(), android::get, Grants.sharedBy("Music"));
        assert music.holds(media + "AUDIO");
        assert !music.holds(media + "IMAGES") && !music.holds(all) && !music.holds(where);
        Grants pictures = new Grants(asked, Map.of(), android::get, Grants.sharedBy("Pictures"));
        assert pictures.holds(media + "IMAGES") && pictures.holds(where) && !pictures.holds(all);
        Grants written = new Grants(asked, Map.of(), android::get, Grants.sharedBy("Documents:w"));
        assert written.holds(all) && !written.holds(media + "IMAGES");
        assert !written.holds(media + "VIDEO");
    }

    public void testTheDesktopsListBoundsTheNormalOnes() {
        Map<String, Integer> android = Map.of("listed", NORMAL, "unlisted", NORMAL, "dangerous", DANGEROUS);
        Grants all = grants(android.keySet(), Map.of(), android);
        assert all.holds("unlisted");
        Grants grants = new Grants(android.keySet(), Map.of(), android::get, Set.of(),
                Set.of("listed", "dangerous"));
        assert grants.holds("listed") && !grants.holds("unlisted") && !grants.holds("dangerous");
    }

    public void testTheDesktopsWordsAndARefusalToExplain() {
        String camera = "android.permission.CAMERA";
        assert Grants.toldBy(null).isEmpty();
        assert Grants.toldBy("camera,").equals(Set.of(camera));
        assert Grants.toldBy("Music").contains("android.permission.READ_MEDIA_AUDIO");
        Grants grants = grants(Set.of(camera), Map.of(), Map.of(camera, DANGEROUS));
        assert !grants.explains(camera);
        grants.refusedOnce(Grants.toldBy("camera"));
        assert grants.explains(camera) && !grants.holds(camera);
        grants.allow(Grants.toldBy("camera"));
        assert !grants.explains(camera) && grants.holds(camera);
    }

    public void testAndroidsOwnListIsRead() {
        PlatformPermissions android = new PlatformPermissions();
        level(NORMAL, android, "android.permission.INTERNET");
        level(DANGEROUS, android, "android.permission.CAMERA");
        level(SIGNATURE, android, "android.permission.INSTALL_PACKAGES");
        assert android.apply("nobody.has.heard.of.this") == null;
    }

    private static Grants grants(Set<String> asked, Map<String, Integer> own, Map<String, Integer> android) {
        return new Grants(asked, own, android::get);
    }

    private static void state(int expected, Grants grants, String permission) {
        int told = grants.requestState(permission);
        assert told == expected : permission + ": " + told;
    }

    private static void level(int expected, PlatformPermissions android, String permission) {
        Integer level = android.apply(permission);
        assert level != null && (level & 0xf) == expected : permission + ": " + level;
    }
}
