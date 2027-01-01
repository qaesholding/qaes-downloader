package com.qaesholding.downloader;

import android.content.Context;
import android.net.Uri;
import android.util.Log;
import android.webkit.WebView;
import java.io.InputStream;

/** Linked only in the separate x86_64 emulator test build. */
final class Smoke {
    static void run(Context context, WebView view) {
        view.postDelayed(() -> view.evaluateJavascript(
            "(function(){ if (!document.querySelector('#quality')) return false;" +
            "if (document.querySelector('#quality').value !== '1080') return false;" +
            "document.querySelector('#mp3').click();" +
            "return document.querySelector('#quality').value === '192' && !!window.qaes && " +
            "document.querySelector('.social').naturalWidth > 0;})()", result -> {
                if (!"true".equals(result)) {
                    Log.e("QAES_TEST", "FAILED WebView UI");
                    return;
                }
                new Thread(() -> {
                    try {
                        for (String type : new String[]{"mp4", "mp3"}) {
                            Uri saved = new Downloader(context).download(
                                "http://127.0.0.1:9484/sample.mp4", type, type.equals("mp4") ? 240 : 192,
                                (p, text) -> Log.i("QAES_TEST", text));
                            boolean audio = type.equals("mp3");
                            if (!saved.getPathSegments().contains(audio ? "audio" : "video"))
                                throw new AssertionError("Wrong MediaStore collection: " + saved);
                            String[] cols = {"relative_path", "is_pending", "mime_type"};
                            try (android.database.Cursor row = context.getContentResolver().query(
                                    saved, cols, null, null, null)) {
                                String folder = audio ? "Music/QaesDownloader" : "Movies/QaesDownloader";
                                if (row == null || !row.moveToFirst() || !row.getString(0).startsWith(folder)
                                        || row.getInt(1) != 0
                                        || !row.getString(2).equals(audio ? "audio/mpeg" : "video/mp4"))
                                    throw new AssertionError("MediaStore item hidden or in unexpected folder");
                                Log.i("QAES_TEST", "Published " + row.getString(2) + " in " + row.getString(0));
                            }
                            try (InputStream in = context.getContentResolver().openInputStream(saved)) {
                                if (in == null || in.read() < 0) throw new AssertionError("Empty file");
                            }
                            Log.i("QAES_TEST", "Saved " + type);
                        }
                        Log.i("QAES_TEST", "PASSED");
                    } catch (Throwable error) {
                        Log.e("QAES_TEST", "FAILED conversion", error);
                    }
                }).start();
            }), 5500);
    }
}
