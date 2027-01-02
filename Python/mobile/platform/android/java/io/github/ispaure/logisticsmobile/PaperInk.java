// Copyright (c) 2026 Marc-Andre Voyer
// SPDX-License-Identifier: MIT

package io.github.ispaure.logisticsmobile;

import android.graphics.Bitmap;

/** Pixel operations for the paper presentation without moving pixels through JNI. */
public final class PaperInk {
    private PaperInk() {}

    private static final int[] DITHER = {0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5};

    public static Bitmap thumbnail(Bitmap source, int extent, float saturation, float contrast,
                                   float opacity, boolean paper) {
        int width = source.getWidth(), height = source.getHeight();
        float scale = Math.min(1f, (float) extent / Math.max(width, height));
        Bitmap bitmap = Bitmap.createScaledBitmap(source, Math.max(1, Math.round(width * scale)),
                                                  Math.max(1, Math.round(height * scale)), true);
        width = bitmap.getWidth();
        height = bitmap.getHeight();
        int[] pixels = new int[width * height];
        try {
            bitmap.getPixels(pixels, 0, width, 0, 0, width, height);
        } finally {
            if (bitmap != source) bitmap.recycle();
        }
        for (int y = 0; y < height; y++) {
            for (int x = 0; x < width; x++) {
                int i = y * width + x, pixel = pixels[i];
                if ((pixel >>> 24) == 0) continue;
                int red = (pixel >>> 16) & 255, green = (pixel >>> 8) & 255, blue = pixel & 255;
                float luma = .299f * red + .587f * green + .114f * blue;
                int dither = DITHER[(y % 4) * 4 + x % 4] - 8;
                int alpha = Math.round((pixel >>> 24) * opacity);
                pixels[i] = (alpha << 24)
                        | (tone(red, luma, saturation, contrast, paper, dither, 22, 230) << 16)
                        | (tone(green, luma, saturation, contrast, paper, dither, 24, 228) << 8)
                        | tone(blue, luma, saturation, contrast, paper, dither, 21, 219);
            }
        }
        return Bitmap.createBitmap(pixels, width, height, Bitmap.Config.ARGB_8888);
    }

    private static int tone(int channel, float luma, float saturation, float contrast,
                            boolean paper, int dither, int low, int high) {
        float value = Math.max(0, Math.min(255, (luma + saturation * (channel - luma) - 127.5f)
                                              * contrast + 127.5f));
        if (!paper) return Math.round(value);
        int level = Math.round(Math.max(0, Math.min(255, value + dither)) * 21 / 255);
        return Math.round(.22f * value + .78f * (low + (high - low) * level / 21f));
    }

    public static Bitmap change(Bitmap before, Bitmap after, int threshold) {
        int width = before.getWidth(), height = before.getHeight();
        if (after.getWidth() != width || after.getHeight() != height) return null;
        int[] older = new int[width * height], newer = new int[width * height];
        before.getPixels(older, 0, width, 0, 0, width, height);
        after.getPixels(newer, 0, width, 0, 0, width, height);
        for (int i = 0; i < older.length; i++) {
            int difference = (older[i] >>> 24) - (newer[i] >>> 24) - threshold;
            int opacity = Math.max(0, Math.min(255, Math.round(difference * 1.18f)));
            older[i] = (older[i] & 0x00ffffff) | (opacity << 24);
        }
        return Bitmap.createBitmap(older, width, height, Bitmap.Config.ARGB_8888);
    }
}
