package com.qaesholding.downloader;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipboardManager;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.WindowManager;
import android.webkit.*;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private final ExecutorService jobs = Executors.newSingleThreadExecutor();
    private WebView view;
    private Downloader active;
    private Uri last;

    private String asset(String name) {
        try (InputStream in = getAssets().open(name);
             ByteArrayOutputStream text = new ByteArrayOutputStream()) {
            byte[] buf = new byte[16384];
            int count;
            while ((count = in.read(buf)) != -1) text.write(buf, 0, count);
            return text.toString(StandardCharsets.UTF_8.name());
        } catch (Exception ex) { throw new IllegalStateException("Missing packaged UI", ex); }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        view = new WebView(this);
        view.setOnApplyWindowInsetsListener((v, insets) -> {
            v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        setContentView(view);
        WebSettings settings = view.getSettings();
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setBlockNetworkLoads(true);
        settings.setJavaScriptEnabled(true);
        view.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView page, String location) {
                if ("https://qaes.invalid/".equals(location)) prefill(getIntent());
            }
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return true;
            }
        });
        view.addJavascriptInterface(new Controls(), "qaes");
        view.loadDataWithBaseURL("https://qaes.invalid/", asset("index.html"), "text/html", "UTF-8", null);
        // TEST_HOOK
    }

    // Never start a transfer from an incoming Intent. The user must confirm on screen.
    private void prefill(Intent intent) {
        if (!Intent.ACTION_VIEW.equals(intent.getAction())) return;
        Uri uri = intent.getData();
        if (uri == null || !"qaesdownloader".equals(uri.getScheme())
                || !"prepare".equals(uri.getAuthority()) || uri.toString().length() > 16384) return;
        String url = uri.getQueryParameter("url");
        if (url == null || url.length() > 4096) return;
        try {
            java.net.URI source = new java.net.URI(url);
            if (!"https".equalsIgnoreCase(source.getScheme()) || source.getHost() == null
                    || source.getUserInfo() != null) return;
            String kind = "mp3".equals(uri.getQueryParameter("format")) ? "mp3" : "mp4";
            String number = uri.getQueryParameter("quality");
            if (number == null || !number.matches("[0-9]{3,4}")) number = "";
            view.evaluateJavascript("prefill(" + JSONObject.quote(source.toASCIIString()) + ","
                + JSONObject.quote(kind) + "," + JSONObject.quote(number) + ")", null);
        } catch (java.net.URISyntaxException ignored) { }
    }

    @Override protected void onDestroy() {
        if (active != null) new Thread(active::cancel).start();
        jobs.shutdown();
        view.removeJavascriptInterface("qaes");
        view.destroy();
        super.onDestroy();
    }

    private void update(String state, String message, int value) {
        if (isDestroyed() || isFinishing()) return;
        view.evaluateJavascript("update(" + JSONObject.quote(state) + "," + JSONObject.quote(message)
            + "," + value + ")", null);
    }

    private void download(String url, String type, int quality) {
        if (active != null || isFinishing() || isDestroyed()) return;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        Downloader current = new Downloader(this);
        active = current;
        jobs.execute(() -> {
            Uri output = null;
            String message;
            try {
                output = current.download(url, type, quality, (n, text) ->
                    runOnUiThread(() -> update("busy", text, n)));
                message = "mp3".equals(type) ? "Audio guardado en Música › QaesDownloader."
                    : "Video guardado en tu galería, álbum QaesDownloader.";
            } catch (Downloader.UserError error) {
                message = error.getMessage();
            } catch (java.util.concurrent.CancellationException error) {
                message = "Descarga cancelada.";
            } catch (Exception error) {
                message = "No se pudo guardar el archivo. Revisa el espacio disponible y vuelve a intentar.";
            }
            final Uri saved = output;
            final String text = message;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                active = null;
                last = saved;
                update(saved != null ? "done" : "error", text, saved != null ? 100 : 0);
            });
        });
    }

    public final class Controls {
        @JavascriptInterface public void download(String url, String type, int quality) {
            runOnUiThread(() -> MainActivity.this.download(url, type, quality));
        }

        @JavascriptInterface public void cancel() {
            runOnUiThread(() -> {
                if (active != null) new Thread(active::cancel).start();
            });
        }

        @JavascriptInterface public void paste() {
            runOnUiThread(() -> {
                ClipboardManager manager = getSystemService(ClipboardManager.class);
                android.content.ClipData data = manager.getPrimaryClip();
                CharSequence text = data != null && data.getItemCount() > 0 ? data.getItemAt(0).getText() : null;
                if (text == null || text.length() > 4096) {
                    Toast.makeText(MainActivity.this, "Copia primero un enlace.", Toast.LENGTH_SHORT).show();
                    return;
                }
                view.evaluateJavascript("paste(" + JSONObject.quote(text.toString().trim()) + ")", null);
            });
        }

        @JavascriptInterface public void open() {
            runOnUiThread(() -> {
                if (last == null) return;
                try {
                    Intent intent = new Intent(Intent.ACTION_VIEW).setDataAndType(last, getContentResolver().getType(last));
                    startActivity(intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
                } catch (Exception ex) {
                    Toast.makeText(MainActivity.this, "Busca el video en la Galería o el audio en Música.", Toast.LENGTH_LONG).show();
                }
            });
        }

        @JavascriptInterface public void licenses() {
            runOnUiThread(() -> {
                android.widget.TextView txt = new android.widget.TextView(MainActivity.this);
                txt.setText(asset("notices.txt"));
                txt.setTextSize(13);
                txt.setPadding(40, 20, 40, 20);
                txt.setTextIsSelectable(true);
                android.widget.ScrollView scroll = new android.widget.ScrollView(MainActivity.this);
                scroll.addView(txt);
                new AlertDialog.Builder(MainActivity.this).setTitle("Hecho por QAES · Licencias")
                    .setView(scroll).setPositiveButton("Cerrar", null).show();
            });
        }
    }
}
