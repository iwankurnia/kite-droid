package org.kitedroid.web;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.webkit.ConsoleMessage;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/** Shows the test's page and says in the log what becomes of it. */
public final class PageActivity extends Activity {
    private static final String TAG = "kdweb";
    private static final String PAGE = "http://web.test:8080/page";

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        WebView view = new WebView(this);
        view.getSettings().setJavaScriptEnabled(true);
        view.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onConsoleMessage(ConsoleMessage message) {
                Log.w(TAG, "console: " + message.message());
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageFinished(WebView shown, String url) {
                Log.w(TAG, "finished: " + url);
            }

            @Override
            public void onReceivedError(WebView shown, WebResourceRequest request, WebResourceError error) {
                Log.w(TAG, "error: " + request.getUrl() + " " + error.getDescription());
            }

            @Override
            public boolean onRenderProcessGone(WebView shown, RenderProcessGoneDetail detail) {
                Log.w(TAG, "drawing process gone, crashed " + detail.didCrash());
                return true;
            }
        });
        setContentView(view);
        view.loadUrl(PAGE);
    }
}
