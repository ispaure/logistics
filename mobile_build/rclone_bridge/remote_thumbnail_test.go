// TEST_STAGE = TestStage.REGRESSION

// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"archive/zip"
	"bytes"
	"context"
	"fmt"
	"hash/crc32"
	"image"
	"image/png"
	"io/fs"
	"testing"
	"time"

	"github.com/rclone/rclone/fs/object"
)

func TestRemoteThumbnailArchiveSelection(t *testing.T) {
	clearSession()
	t.Cleanup(clearSession)
	ctx := context.Background()
	if _, err := importPackage(cryptPackage(t, "Cloud:thumbnail-archives"), ""); err != nil {
		t.Fatal(err)
	}
	cloud, err := remote(ctx, "Cloud")
	if err != nil {
		t.Fatal(err)
	}
	var imageData bytes.Buffer
	if err := png.Encode(&imageData, image.NewGray(image.Rect(0, 0, 1, 1))); err != nil {
		t.Fatal(err)
	}
	want, err := nativeThumbnail(ctx, imageData.Bytes(), 1, 1)
	if err != nil {
		t.Fatal(err)
	}
	type entry struct {
		name string
		mode fs.FileMode
		size uint64
	}
	for _, test := range []struct {
		name    string
		entries []entry
		pages   int
		winner  int
		wantErr string
	}{
		{
			name: "cover.cbz",
			entries: []entry{
				{name: "000.png"}, {name: "z-cover.png"}, {name: "a-COVER/page.JPG"},
				{name: "A-cover/PAGE.jpg"}, {name: "a-COVER/page.JPG"},
				{name: "../cover.png"}, {name: "0-cover.png", mode: fs.ModeDir},
				{name: "1-cover.png", size: 16*1024*1024 + 1}, {name: "2-cover.gif"},
			},
			winner: 2,
		},
		{
			name:    "pages.zip",
			entries: []entry{{name: "Ä/02.JPEG"}, {name: "ä/01.WebP"}},
			winner:  1,
		},
		{
			name:    "large.epub",
			entries: []entry{{name: "art/DISCOVER.png"}},
			pages:   9999,
		},
		{
			name:    "too-many.zip",
			entries: []entry{{name: "cover.png"}},
			pages:   10000,
			wantErr: "invalid preview archive",
		},
		{
			name:    "empty.zip",
			entries: []entry{{name: "cover.txt"}},
			winner:  -1,
			wantErr: "no preview image",
		},
	} {
		t.Run(test.name, func(t *testing.T) {
			var data bytes.Buffer
			archive := zip.NewWriter(&data)
			for i := 0; i < test.pages; i++ {
				if _, err := archive.CreateHeader(&zip.FileHeader{Name: fmt.Sprintf("Pages/%05d.JPG", i), Method: zip.Store}); err != nil {
					t.Fatal(err)
				}
			}
			for i, entry := range test.entries {
				var payload []byte
				if i == test.winner {
					payload = imageData.Bytes()
				}
				header := &zip.FileHeader{
					Name: entry.name, Method: zip.Store, CRC32: crc32.ChecksumIEEE(payload),
					CompressedSize64: uint64(len(payload)), UncompressedSize64: max(uint64(len(payload)), entry.size),
				}
				header.SetMode(entry.mode)
				member, err := archive.CreateRaw(header)
				if err != nil {
					t.Fatal(err)
				}
				if _, err := member.Write(payload); err != nil {
					t.Fatal(err)
				}
			}
			if err := archive.Close(); err != nil {
				t.Fatal(err)
			}
			info := object.NewStaticObjectInfo(test.name, time.Now(), int64(data.Len()), true, nil, cloud)
			if _, err := cloud.Put(ctx, bytes.NewReader(data.Bytes()), info); err != nil {
				t.Fatal(err)
			}
			result, err := remoteThumbnail(ctx, "Cloud", test.name, "", 1, 1)
			if test.wantErr != "" {
				if err == nil || err.Error() != test.wantErr {
					t.Fatalf("got %v, want %q", err, test.wantErr)
				}
				return
			}
			if err != nil || result["data"] != want["data"] {
				t.Fatalf("thumbnail did not come from the expected member: %v", err)
			}
		})
	}
}
