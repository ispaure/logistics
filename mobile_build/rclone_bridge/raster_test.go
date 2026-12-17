// TEST_STAGE = TestStage.REGRESSION

// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"bytes"
	"context"
	"image"
	"image/color"
	"image/draw"
	"image/gif"
	"image/jpeg"
	"image/png"
	"io"
	"testing"

	"github.com/woozymasta/tga"
	"golang.org/x/image/bmp"
	"golang.org/x/image/tiff"
)

func TestSharedRasterDecoders(t *testing.T) {
	source := image.NewRGBA(image.Rect(0, 0, 24, 12))
	shade := color.RGBA{R: 64, G: 128, B: 192, A: 255}
	draw.Draw(source, source.Bounds(), image.NewUniform(shade), image.Point{}, draw.Src)
	encoders := map[string]func(io.Writer, image.Image) error{
		"PNG":  png.Encode,
		"JPEG": func(w io.Writer, m image.Image) error { return jpeg.Encode(w, m, nil) },
		"BMP":  bmp.Encode,
		"TIFF": func(w io.Writer, m image.Image) error { return tiff.Encode(w, m, nil) },
		"TGA":  tga.Encode,
		"GIF":  func(w io.Writer, m image.Image) error { return gif.Encode(w, m, nil) },
	}
	for format, encode := range encoders {
		t.Run(format, func(t *testing.T) {
			var encoded bytes.Buffer
			if err := encode(&encoded, source); err != nil {
				t.Fatal(err)
			}
			if _, _, err := openRaster(encoded.Bytes(), 32); err == nil {
				t.Fatal("image larger than the pixel limit was accepted")
			}
			frame, orientation, err := openRaster(encoded.Bytes(), 1000)
			if err != nil {
				t.Fatal(err)
			}
			width, height := fitRaster(frame.Bounds().Dx(), frame.Bounds().Dy(), 12, 12)
			drawable, err := drawRaster(context.Background(), frame, orientation, width, height)
			if err != nil {
				t.Fatal(err)
			}
			if drawable.Bounds() != image.Rect(0, 0, 12, 6) {
				t.Fatalf("unexpected bounds: %v", drawable.Bounds())
			}
			pixel := drawable.RGBAAt(3, 3)
			if pixel.A != 255 || pixel.R < 40 || pixel.R > 90 || pixel.G < 100 || pixel.G > 160 || pixel.B < 160 || pixel.B > 224 {
				t.Fatalf("unexpected decoded pixel: %v", pixel)
			}
		})
	}
}

func TestSharedRasterUsesPremultipliedAlpha(t *testing.T) {
	source := image.NewNRGBA(image.Rect(0, 0, 2, 1))
	source.SetNRGBA(0, 0, color.NRGBA{R: 200, G: 120, B: 20, A: 128})
	drawable, err := drawRaster(context.Background(), source, 2, 2, 1)
	if err != nil {
		t.Fatal(err)
	}
	if pixel := drawable.RGBAAt(1, 0); pixel != (color.RGBA{R: 100, G: 60, B: 10, A: 128}) {
		t.Fatalf("expected mirrored premultiplied RGBA, got %v", pixel)
	}
}
