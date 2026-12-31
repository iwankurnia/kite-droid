package org.kitedroid.services;

import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.webkit.IWebViewUpdateService;
import android.webkit.WebViewProviderResponse;
import java.io.File;
import java.util.function.Supplier;
import org.kitedroid.start.BadPackage;
import org.kitedroid.start.PackageReader;

/** Which package shows web pages: the one Android's own image brings, where the box has it. */
final class WebViewHandler extends Handler {
    static final String PACKAGE = "com.android.webview";
    /** Android numbers them from nought: {@code ...Service0} and on. */
    static final String DRAWING_SERVICE = "org.chromium.content.app.SandboxedProcessService";

    private final File apk;
    /** Android's package manager, there once the runtime is up. */
    private final Supplier<PackageManager> packages;
    /** Read once: {@link #provider}. */
    private PackageInfo provider;

    WebViewHandler(File apk, Supplier<PackageManager> packages) {
        super(IWebViewUpdateService.class);
        this.apk = apk;
        this.packages = packages;
    }

    WebViewProviderResponse waitForAndGetProvider() {
        PackageInfo found = provider();
        return new WebViewProviderResponse(found, found == null
                ? WebViewProviderResponse.STATUS_FAILED_LISTING_WEBVIEW_PACKAGES
                : WebViewProviderResponse.STATUS_SUCCESS);
    }

    PackageInfo getCurrentWebViewPackage() {
        return provider();
    }

    String getCurrentWebViewPackageName() {
        PackageInfo found = provider();
        return found == null ? null : found.packageName;
    }

    /**
     * The web view's package once it was asked for, else null: for the package service. A field,
     * because every method of a handler answers one of the interface's.
     */
    final Supplier<PackageInfo> held = () -> {
        synchronized (this) {
            return provider;
        }
    };

    private synchronized PackageInfo provider() {
        if (provider == null && apk.isFile()) {
            try {
                provider = PackageReader.webView(packages.get(), apk);
            } catch (BadPackage bad) {
                throw new IllegalStateException("cannot read the web view's package " + apk, bad);
            }
        }
        return provider;
    }
}
