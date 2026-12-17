// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"errors"
	"image/png"
	"io"
	"os"

	"golang.org/x/sys/unix"
)

func nativeThumbnail(ctx context.Context, data []byte, width, height int) (map[string]string, error) {
	const maxThumbnailEdge = 1024
	if width < 1 || height < 1 || width > maxThumbnailEdge || height > maxThumbnailEdge {
		return nil, errors.New("invalid thumbnail dimensions")
	}
	original, orientation, err := openRaster(data, 16*1024*1024)
	if err != nil {
		return nil, err
	}
	displayWidth, displayHeight := original.Bounds().Dx(), original.Bounds().Dy()
	if orientation >= 5 {
		displayWidth, displayHeight = displayHeight, displayWidth
	}
	width, height = fitRaster(displayWidth, displayHeight, width, height)
	small, err := drawRaster(ctx, original, orientation, width, height)
	if err != nil {
		return nil, err
	}
	var output bytes.Buffer
	if err = png.Encode(&output, small); err != nil {
		return nil, err
	}
	return map[string]string{"data": base64.StdEncoding.EncodeToString(output.Bytes())}, nil
}

func cryptThumbnail(ctx context.Context, name, encrypted, identity, password, member string, fd, width, height int) (map[string]string, error) {
	var data []byte
	if member != "" {
		result, err := readCryptArchive(ctx, name, encrypted, identity, password, member, fd)
		if err != nil {
			return nil, err
		}
		data = result.data
	} else {
		_, reader, err := openCryptReader(ctx, name, encrypted, identity, fd)
		if err != nil {
			return nil, err
		}
		defer reader.file.Close()
		if reader.size > 16*1024*1024 {
			return nil, errors.New("image exceeds preview buffer")
		}
		stream, err := reader.stream(0, -1)
		if err != nil {
			return nil, err
		}
		defer stream.Close()
		data, err = readBounded(ctx, stream, 16*1024*1024)
		if err != nil {
			return nil, err
		}
	}
	return nativeThumbnail(ctx, data, width, height)
}

func fileThumbnail(ctx context.Context, fd, width, height int) (map[string]string, error) {
	if fd < 3 {
		return nil, errors.New("invalid image descriptor")
	}
	copied, err := unix.Dup(fd)
	if err != nil {
		return nil, err
	}
	file := os.NewFile(uintptr(copied), "image-preview")
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > 16*1024*1024 {
		return nil, errors.New("invalid preview file")
	}
	data, err := readBounded(ctx, io.NewSectionReader(file, 0, info.Size()), 16*1024*1024)
	if err != nil {
		return nil, err
	}
	return nativeThumbnail(ctx, data, width, height)
}
