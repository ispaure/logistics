// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

/*
#include <stdlib.h>
*/
import "C"

import (
	"bytes"
	"context"
	"errors"
	"image"
	"image/draw"
	_ "image/gif"
	_ "image/jpeg"
	_ "image/png"
	"io"
	"unsafe"

	"github.com/woozymasta/tga"
	_ "golang.org/x/image/bmp"
	xdraw "golang.org/x/image/draw"
	_ "golang.org/x/image/tiff"
	_ "golang.org/x/image/webp"
)

func openRaster(data []byte, maxPixels int64) (image.Image, int, error) {
	input := bytes.NewReader(data)
	config, format, err := image.DecodeConfig(input)
	var decode func(io.Reader) (image.Image, error)
	decode = func(r io.Reader) (image.Image, error) {
		frame, _, err := image.Decode(r)
		return frame, err
	}
	if errors.Is(err, image.ErrFormat) {
		input.Reset(data)
		config, err = tga.DecodeConfig(input)
		decode = tga.Decode
	}
	if err != nil {
		return nil, 1, err
	}
	if config.Width < 1 || config.Height < 1 || int64(config.Width) > maxPixels/int64(config.Height) {
		return nil, 1, errors.New("image exceeds decode dimensions")
	}
	input.Reset(data)
	frame, err := decode(input)
	if err != nil {
		return nil, 1, err
	}
	// A GIF frame can start inside its logical canvas. Keep its coordinates.
	if format == "gif" && frame.Bounds() != image.Rect(0, 0, config.Width, config.Height) {
		canvas := image.NewRGBA(image.Rect(0, 0, config.Width, config.Height))
		draw.Draw(canvas, frame.Bounds(), frame, frame.Bounds().Min, draw.Src)
		frame = canvas
	}
	return frame, imageOrientation(data), nil
}

func fitRaster(width, height, maxWidth, maxHeight int) (int, int) {
	if maxWidth*height > maxHeight*width {
		return max(1, maxHeight*width/height), maxHeight
	}
	return maxWidth, max(1, maxWidth*height/width)
}

func drawRaster(ctx context.Context, source image.Image, orientation, width, height int) (*image.RGBA, error) {
	bounds := source.Bounds()
	if orientation == 1 && width == bounds.Dx() && height == bounds.Dy() {
		if rgba, ok := source.(*image.RGBA); ok && rgba.Stride == width*4 {
			return rgba, nil
		}
	}
	dst := image.NewRGBA(image.Rect(0, 0, width, height))
	if orientation == 1 {
		xdraw.ApproxBiLinear.Scale(dst, dst.Bounds(), source, bounds, draw.Src, nil)
		return dst, ctx.Err()
	}
	encodedWidth, encodedHeight := bounds.Dx(), bounds.Dy()
	viewWidth, viewHeight := encodedWidth, encodedHeight
	if orientation >= 5 {
		viewWidth, viewHeight = viewHeight, viewWidth
	}
	for y := 0; y < height; y++ {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		for x := 0; x < width; x++ {
			sx, sy := encodedPoint(x*viewWidth/width, y*viewHeight/height, encodedWidth, encodedHeight, orientation)
			dst.Set(x, y, source.At(bounds.Min.X+sx, bounds.Min.Y+sy))
		}
	}
	return dst, nil
}

// LogisticsRasterRGBA returns tightly packed premultiplied RGBA in malloc'd storage.
// The caller owns the returned pointer and can transfer it to a native pixel provider.
//
//export LogisticsRasterRGBA
func LogisticsRasterRGBA(input unsafe.Pointer, size C.size_t, maxWidth, maxHeight C.int, width, height *C.int) (pixels unsafe.Pointer) {
	defer func() {
		if recover() != nil {
			pixels = nil
		}
	}()
	if input == nil || size == 0 || size > 128*1024*1024 || width == nil || height == nil ||
		maxWidth < 1 || maxHeight < 1 || maxWidth > 32768 || maxHeight > 32768 {
		return nil
	}
	data := unsafe.Slice((*byte)(input), int(size))
	source, orientation, err := openRaster(data, 32*1024*1024)
	if err != nil {
		return nil
	}
	x, y := source.Bounds().Dx(), source.Bounds().Dy()
	if orientation >= 5 {
		x, y = y, x
	}
	if x > int(maxWidth) || y > int(maxHeight) {
		x, y = fitRaster(x, y, int(maxWidth), int(maxHeight))
	}
	frame, err := drawRaster(context.Background(), source, orientation, x, y)
	if err != nil {
		return nil
	}
	*width, *height = C.int(x), C.int(y)
	return C.CBytes(frame.Pix[:x*y*4])
}
