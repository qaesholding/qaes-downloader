package com.qaesholding.downloader;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;
import android.system.Os;

import org.json.JSONObject;

import java.io.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Map;
import java.util.concurrent.CancellationException;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/** One private job at a time. No account, remote backend or shared storage permissions. */
final class Downloader {
    interface Progress { void show(int percent, String message); }

    private final Context context;
    private volatile boolean cancelled;
    private volatile File work;
    private volatile Process process;

    Downloader(Context context) { this.context = context.getApplicationContext(); }

    void cancel() {
        cancelled = true;
        File folder = work;
        if (folder == null) return;
        try {
            new File(folder, "cancel").createNewFile();
        } catch (IOException ignored) { }
        // Let the converter terminate its child first. Interrupt blocked network requests too.
        Process child = process;
        if (child != null) {
            try {
                if (!child.waitFor(2, java.util.concurrent.TimeUnit.SECONDS)) child.destroyForcibly();
            } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        }
    }

    private void check() {
        if (cancelled) throw new CancellationException();
    }

    private void copy(InputStream in, OutputStream out) throws IOException {
        byte[] buf = new byte[128 * 1024];
        int n;
        while ((n = in.read(buf)) != -1) {
            check();
            out.write(buf, 0, n);
        }
    }

    private static void removeTree(File file) {
        if (!Files.isSymbolicLink(file.toPath())) {
            File[] children = file.listFiles();
            if (children != null) for (File child : children) removeTree(child);
        }
        file.delete();
    }

    private static File child(File root, String name) throws IOException {
        File dest = new File(root, name);
        if (!dest.getCanonicalPath().startsWith(root.getCanonicalPath() + File.separator))
            throw new IOException("Invalid runtime path");
        return dest;
    }

    // Only install files embedded in the signed APK. The executables themselves
    // live exclusively in nativeLibraryDir, managed by Android's package manager.
    private File setup() throws Exception {
        File root = new File(context.getNoBackupFilesDir(), "runtime");
        String build = Long.toString(context.getPackageManager()
            .getPackageInfo(context.getPackageName(), 0).lastUpdateTime);
        File marker = new File(root, "complete-" + build);
        if (marker.exists()) return root;
        removeTree(root);
        if (!root.mkdirs()) throw new IOException("Cannot create runtime");
        try (ZipInputStream zip = new ZipInputStream(context.getAssets().open("runtime.zip"))) {
            ZipEntry entry;
            while ((entry = zip.getNextEntry()) != null) {
                if (entry.isDirectory()) continue;
                File dest = child(root, entry.getName());
                dest.getParentFile().mkdirs();
                try (OutputStream out = new BufferedOutputStream(new FileOutputStream(dest))) {
                    copy(zip, out);
                }
            }
        }
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                context.getAssets().open("links.tsv"), StandardCharsets.UTF_8))) {
            String row;
            while ((row = reader.readLine()) != null) {
                String[] fields = row.split("\t");
                File dest = child(root, fields[0]);
                if (fields[1].startsWith("/") || fields[1].contains("..")) throw new IOException("Invalid link");
                Os.symlink(fields[1], dest.getAbsolutePath());
            }
        }
        if (!marker.createNewFile()) throw new IOException("Incomplete runtime");
        return root;
    }

    private Process start(File root) throws IOException {
        String bin = context.getApplicationInfo().nativeLibraryDir;
        ProcessBuilder builder = new ProcessBuilder(bin + "/libpython.so", "-B", "-s", "-u",
            new File(root, "engine.py").getAbsolutePath());
        builder.directory(work);
        builder.redirectErrorStream(true);
        Map<String, String> env = builder.environment();
        String python = new File(root, "python/usr").getAbsolutePath();
        env.put("LD_LIBRARY_PATH", python + "/lib:" + new File(root, "ffmpeg/usr/lib").getAbsolutePath());
        env.put("SSL_CERT_FILE", python + "/etc/tls/cert.pem");
        env.put("QAES_BIN", bin);
        env.put("PATH", bin + File.pathSeparator + env.get("PATH"));
        env.put("PYTHONHOME", python);
        env.put("PYTHONPATH", new File(root, "yt-dlp").getAbsolutePath());
        env.put("PYTHONUTF8", "1");
        env.put("TMPDIR", work.getAbsolutePath());
        env.put("HOME", work.getAbsolutePath());
        return builder.start();
    }

    private Uri publish(File result, String name, boolean audio) throws IOException {
        ContentResolver resolver = context.getContentResolver();
        ContentValues data = new ContentValues();
        String safe = name.replaceAll("[\\p{Cntrl}\\\\/:*?\"<>|\\p{Cf}]", " ").trim();
        if (safe.isEmpty() || safe.startsWith(".")) safe = "QaesDownloader";
        while (safe.getBytes(StandardCharsets.UTF_8).length > 180)
            safe = safe.substring(0, safe.offsetByCodePoints(safe.length(), -1));
        data.put(MediaStore.MediaColumns.DISPLAY_NAME, safe + (audio ? ".mp3" : ".mp4"));
        data.put(MediaStore.MediaColumns.MIME_TYPE, audio ? "audio/mpeg" : "video/mp4");
        String folder = audio ? Environment.DIRECTORY_MUSIC : Environment.DIRECTORY_MOVIES;
        Uri collection = audio ? MediaStore.Audio.Media.EXTERNAL_CONTENT_URI
                : MediaStore.Video.Media.EXTERNAL_CONTENT_URI;
        data.put(MediaStore.MediaColumns.RELATIVE_PATH, folder + "/QaesDownloader");
        data.put(MediaStore.MediaColumns.IS_PENDING, 1);
        Uri uri = resolver.insert(collection, data);
        if (uri == null) throw new IOException("Cannot create download");
        boolean completed = false;
        try {
            try (InputStream in = new FileInputStream(result);
                    OutputStream out = resolver.openOutputStream(uri, "w")) {
                if (out == null) throw new IOException("Cannot save download");
                copy(in, out);
            }
            check();
            data.clear();
            data.put(MediaStore.MediaColumns.IS_PENDING, 0);
            if (resolver.update(uri, data, null, null) != 1) throw new IOException("Cannot publish");
            completed = true;
            return uri;
        } finally {
            if (!completed) resolver.delete(uri, null, null);
        }
    }

    Uri download(String url, String type, int quality, Progress progress) throws Exception {
        if (url == null || url.length() > 4096 || !("mp4".equals(type) || "mp3".equals(type)))
            throw new UserError("Revisa el enlace y el formato.");
        URI parsed;
        try { parsed = new URI(url.trim()); }
        catch (Exception error) { throw new UserError("Pega el enlace completo de la publicación."); }
        if (!("https".equalsIgnoreCase(parsed.getScheme()) || "http".equalsIgnoreCase(parsed.getScheme()))
                || parsed.getHost() == null || parsed.getUserInfo() != null)
            throw new UserError("Pega el enlace público de una sola publicación.");
        check();
        progress.show(0, "Preparando QaesDownloader…");
        File runtime = setup();
        File temp = new File(context.getCacheDir(), "job");
        removeTree(temp);
        if (!temp.mkdirs()) throw new IOException("Cannot create job");
        work = temp;
        try {
            check();
            progress.show(1, "Analizando la publicación…");
            process = start(runtime);
            JSONObject request = new JSONObject().put("url", parsed.toASCIIString())
                .put("format", type).put("quality", quality);
            try (OutputStream in = process.getOutputStream()) {
                in.write(request.toString().getBytes(StandardCharsets.UTF_8));
            }
            String title = null, error = null;
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                    process.getInputStream(), StandardCharsets.UTF_8))) {
                String row;
                while ((row = reader.readLine()) != null) {
                    if (!row.startsWith("{")) continue;
                    JSONObject data = new JSONObject(row);
                    if (data.has("error")) error = data.getString("error");
                    if (data.has("title")) title = data.getString("title");
                    if (data.has("progress")) {
                        int n = data.getInt("progress");
                        progress.show(n, n < 85 ? "Descargando · " + n + " %" : "Preparando archivo…");
                    }
                }
            }
            int result = process.waitFor();
            check();
            if (error != null) throw new UserError(error);
            File output = new File(temp, "result." + type);
            if (result != 0 || title == null || output.length() == 0)
                throw new UserError("No se pudo procesar la publicación. Revisa el enlace y el espacio libre.");
            progress.show(95, "mp3".equals(type) ? "Guardando en Música…" : "Guardando en la Galería…");
            return publish(output, title, "mp3".equals(type));
        } finally {
            Process child = process;
            if (child != null && child.isAlive()) child.destroyForcibly();
            process = null;
            work = null;
            removeTree(temp);
        }
    }

    static final class UserError extends Exception {
        UserError(String text) { super(text); }
    }
}
