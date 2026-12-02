// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"context"
	"errors"
	"io"
	"path"
	"strings"

	"github.com/rclone/rclone/backend/crypt"
	"github.com/rclone/rclone/fs"
	"github.com/yeka/zip"
)

type remoteReaderAt struct {
	ctx    context.Context
	object fs.Object
	cipher *crypt.Cipher
}

func (reader remoteReaderAt) open(ctx context.Context, offset, limit int64) (io.ReadCloser, error) {
	end := int64(-1)
	if limit >= 0 {
		end = offset + limit - 1
	}
	return reader.object.Open(ctx, &fs.RangeOption{Start: offset, End: end})
}
func (reader remoteReaderAt) ReadAt(buffer []byte, offset int64) (int, error) {
	var stream io.ReadCloser
	var err error
	if reader.cipher != nil {
		stream, err = reader.cipher.DecryptDataSeek(reader.ctx, reader.open, offset, int64(len(buffer)))
	} else {
		stream, err = reader.open(reader.ctx, offset, int64(len(buffer)))
	}
	if err != nil {
		return 0, err
	}
	defer stream.Close()
	return io.ReadFull(stream, buffer)
}

func selectPreviewImage(files []*zip.File) *zip.File {
	var best *zip.File
	var bestName string
	var bestCover bool
	for _, file := range files {
		switch strings.ToLower(path.Ext(file.Name)) {
		case ".png", ".jpg", ".jpeg", ".webp":
		default:
			continue
		}
		if file.UncompressedSize64 > 16*1024*1024 || !validPath(file.Name) || file.FileInfo().IsDir() {
			continue
		}
		name := strings.ToLower(file.Name)
		cover := strings.Contains(name, "cover")
		// Strict comparison keeps the first archive entry when names tie.
		if best == nil || (cover && !bestCover) || (cover == bestCover && name < bestName) {
			best, bestName, bestCover = file, name, cover
		}
	}
	return best
}

func remoteThumbnail(ctx context.Context, name, p, password string, width, height int) (map[string]string, error) {
	if !validPath(p) || p == "" {
		return nil, errors.New("invalid preview path")
	}
	var cipher *crypt.Cipher
	backing, objectPath := name, p
	if kind, _ := store.GetValue(name, "type"); kind == "crypt" {
		var root string
		var err error
		cipher, backing, root, _, err = cryptConnection(name)
		if err != nil {
			return nil, err
		}
		objectPath = path.Join(root, cipher.EncryptFileName(p))
	}
	backend, err := remote(ctx, backing)
	if err != nil {
		return nil, err
	}
	object, err := backend.NewObject(ctx, objectPath)
	if err != nil {
		return nil, err
	}
	size := object.Size()
	if cipher != nil {
		size, err = cipher.DecryptedSize(size)
		if err != nil {
			return nil, err
		}
	}
	source := remoteReaderAt{ctx, object, cipher}
	suffix := strings.ToLower(path.Ext(p))
	var data []byte
	if suffix == ".zip" || suffix == ".cbz" || suffix == ".epub" {
		archive, err := zip.NewReader(source, size)
		if err != nil || len(archive.File) > 10000 {
			return nil, errors.New("invalid preview archive")
		}
		file := selectPreviewImage(archive.File)
		if file == nil {
			return nil, errors.New("no preview image")
		}
		if file.IsEncrypted() {
			if password == "" {
				return nil, archivePasswordError
			}
			file.SetPassword(password)
		}
		stream, err := file.Open()
		if err != nil {
			return nil, archivePasswordError
		}
		data, err = readBounded(ctx, stream, 16*1024*1024)
		closeErr := stream.Close()
		if err != nil || closeErr != nil {
			return nil, archivePasswordError
		}
	} else {
		if size > 16*1024*1024 || size < 0 {
			return nil, errors.New("image exceeds preview buffer")
		}
		data = make([]byte, int(size))
		if _, err = source.ReadAt(data, 0); err != nil {
			return nil, err
		}
	}
	return nativeThumbnail(ctx, data, width, height)
}
