package com.qaesholding.downloader;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Context;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import java.io.InputStream;

/** Linked only in the separate headless x86_64 emulator test build. */
public final class Smoke extends Instrumentation {
    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    @Override public void onStart() {
        Context context = getTargetContext();
        Bundle result = new Bundle();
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
                    result.putString(type, row.getString(2) + " in " + row.getString(0));
                }
                try (InputStream in = context.getContentResolver().openInputStream(saved)) {
                    if (in == null || in.read() < 0) throw new AssertionError("Empty file");
                }
            }
            result.putString("qaes", "PASSED");
            finish(Activity.RESULT_OK, result);
        } catch (Throwable error) {
            Log.e("QAES_TEST", "FAILED conversion", error);
            result.putString("error", error.toString());
            finish(Activity.RESULT_CANCELED, result);
        }
    }
}
