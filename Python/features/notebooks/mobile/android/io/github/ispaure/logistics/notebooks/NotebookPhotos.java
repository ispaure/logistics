// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package io.github.ispaure.logistics.notebooks;

import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorSpace;
import android.graphics.ImageDecoder;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Rect;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.Build;
import android.provider.MediaStore;
import androidx.core.content.FileProvider;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;

/** System picker and camera results become bounded, oriented notebook PNGs. */
public final class NotebookPhotos {
    private static final int EDGE = 1600;
    private static final int PNG_LIMIT = 1280 * 1024;
    private static final int INPUT_LIMIT = 128 * 1024 * 1024;
    private static final int URI_FLAGS = Intent.FLAG_GRANT_READ_URI_PERMISSION
            | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;

    private NotebookPhotos() {}

    public static final class CaptureProvider extends FileProvider {}

    public static Intent choose(Context context) {
        if (Build.VERSION.SDK_INT >= 33) {
            Intent picker = new Intent(MediaStore.ACTION_PICK_IMAGES).setType("image/*");
            if (picker.resolveActivity(context.getPackageManager()) != null) return picker;
        }
        return new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("image/*")
                .addCategory(Intent.CATEGORY_OPENABLE).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
    }

    public static boolean cameraAvailable(Context context) {
        return new Intent(MediaStore.ACTION_IMAGE_CAPTURE).resolveActivity(context.getPackageManager()) != null;
    }

    private static File staged(Context context, String directory, String suffix) throws IOException {
        File folder = new File(context.getCacheDir(), directory);
        if (!folder.mkdirs() && !folder.isDirectory()) throw new IOException("Cannot stage the photo.");
        File[] old = folder.listFiles();
        if (old != null) {
            long cutoff = System.currentTimeMillis() - 24 * 60 * 60 * 1000L;
            for (File entry : old) {
                if (entry.getName().startsWith("photo-") && entry.lastModified() < cutoff) entry.delete();
            }
        }
        return File.createTempFile("photo-", suffix, folder);
    }

    public static Capture camera(Context context) throws IOException {
        return new Capture(context, staged(context, "NotebookCamera", ".jpg"));
    }

    public static final class Capture {
        private final Context context;
        private final File file;
        private final Uri uri;

        private Capture(Context context, File file) {
            this.context = context;
            this.file = file;
            try {
                uri = FileProvider.getUriForFile(context, context.getPackageName() + ".notebook-camera", file);
            } catch (RuntimeException failure) {
                file.delete();
                throw failure;
            }
        }

        public Intent intent() {
            Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, uri);
            intent.setClipData(ClipData.newRawUri("Notebook photo", uri));
            return intent.addFlags(URI_FLAGS);
        }

        public byte[] png() throws IOException {
            return encode(file);
        }

        public void close() {
            try {
                context.revokeUriPermission(uri, URI_FLAGS);
            } finally {
                file.delete();
            }
        }
    }

    public static byte[] png(Context context, Uri uri) throws IOException {
        if (!"content".equals(uri.getScheme())) throw new IOException("Choose a photo from the system picker.");
        File file = staged(context, "NotebookPhotoDecode", ".image");
        try {
            try (InputStream source = context.getContentResolver().openInputStream(uri);
                 FileOutputStream out = new FileOutputStream(file)) {
                if (source == null) throw new IOException("Could not read the selected photo.");
                byte[] chunk = new byte[64 * 1024];
                int total = 0;
                for (int read; (read = source.read(chunk)) != -1;) {
                    total += read;
                    if (total > INPUT_LIMIT) throw new IOException("Choose a photo smaller than 128 MiB.");
                    out.write(chunk, 0, read);
                }
            }
            return encode(file);
        } finally {
            file.delete();
        }
    }

    private static byte[] encode(File file) throws IOException {
        if (file.length() <= 0 || file.length() > INPUT_LIMIT) {
            throw new IOException("The photo is empty or exceeds 128 MiB.");
        }
        Bitmap bitmap;
        if (Build.VERSION.SDK_INT >= 28) {
            bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(file), (decoder, info, source) -> {
                decoder.setAllocator(ImageDecoder.ALLOCATOR_SOFTWARE);
                decoder.setTargetColorSpace(ColorSpace.get(ColorSpace.Named.SRGB));
                int width = info.getSize().getWidth(), height = info.getSize().getHeight();
                if (Math.max(width, height) > EDGE) {
                    decoder.setTargetSize(dimension(width, height, EDGE), dimension(height, width, EDGE));
                }
            });
        } else {
            bitmap = legacyDecode(file);
        }
        if (bitmap == null) throw new IOException("Could not decode the photo.");
        try {
            Paint paint = new Paint(Paint.FILTER_BITMAP_FLAG);
            for (int edge = EDGE; edge >= 320; edge = edge * 3 / 4) {
                int width = dimension(bitmap.getWidth(), bitmap.getHeight(), edge);
                int height = dimension(bitmap.getHeight(), bitmap.getWidth(), edge);
                Bitmap flattened = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
                try {
                    flattened.setHasAlpha(false);
                    Canvas canvas = new Canvas(flattened);
                    canvas.drawColor(Color.WHITE);
                    canvas.drawBitmap(bitmap, null, new Rect(0, 0, width, height), paint);
                    ByteArrayOutputStream output = new ByteArrayOutputStream();
                    if (flattened.compress(Bitmap.CompressFormat.PNG, 100, output) && output.size() <= PNG_LIMIT) {
                        return output.toByteArray();
                    }
                } finally {
                    flattened.recycle();
                }
            }
        } finally {
            bitmap.recycle();
        }
        throw new IOException("Could not fit the photo in a notebook PNG.");
    }

    private static int dimension(int size, int other, int edge) {
        return Math.max(1, Math.round(size * Math.min(1.0f, (float) edge / Math.max(size, other))));
    }

    private static Bitmap legacyDecode(File file) {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        BitmapFactory.decodeFile(file.getPath(), options);
        if (options.outWidth <= 0 || options.outHeight <= 0) return null;
        options.inSampleSize = 1;
        int length = Math.max(options.outWidth, options.outHeight);
        while (length / options.inSampleSize > EDGE * 2) options.inSampleSize *= 2;
        options.inJustDecodeBounds = false;
        options.inPreferredConfig = Bitmap.Config.ARGB_8888;
        Bitmap bitmap = BitmapFactory.decodeFile(file.getPath(), options);
        if (bitmap == null) return null;
        int orientation;
        try {
            orientation = new ExifInterface(file.getPath()).getAttributeInt(
                    ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL);
        } catch (IOException unsupported) {
            return bitmap;
        }
        Matrix transform = new Matrix();
        switch (orientation) {
            case ExifInterface.ORIENTATION_FLIP_HORIZONTAL: transform.setScale(-1, 1); break;
            case ExifInterface.ORIENTATION_ROTATE_180: transform.setRotate(180); break;
            case ExifInterface.ORIENTATION_FLIP_VERTICAL: transform.setScale(1, -1); break;
            case ExifInterface.ORIENTATION_TRANSPOSE: transform.setRotate(90); transform.postScale(-1, 1); break;
            case ExifInterface.ORIENTATION_ROTATE_90: transform.setRotate(90); break;
            case ExifInterface.ORIENTATION_TRANSVERSE: transform.setRotate(-90); transform.postScale(-1, 1); break;
            case ExifInterface.ORIENTATION_ROTATE_270: transform.setRotate(-90); break;
            default: return bitmap;
        }
        Bitmap rotated = Bitmap.createBitmap(bitmap, 0, 0, bitmap.getWidth(), bitmap.getHeight(), transform, true);
        if (rotated != bitmap) bitmap.recycle();
        return rotated;
    }
}
