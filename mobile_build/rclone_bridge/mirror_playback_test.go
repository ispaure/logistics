// TEST_STAGE = TestStage.REGRESSION

// Copyright (c) 2026 Marc-Andre Voyer
// SPDX-License-Identifier: MIT

package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/rclone/rclone/fs"
	"github.com/rclone/rclone/fs/object"
)

func TestMirrorPlaybackReceiptsDuringThrottledPull(t *testing.T) {
	clearSession()
	t.Cleanup(clearSession)
	if _, err := importPackage(cryptPackage(t, "Cloud:playback-fixture"), ""); err != nil {
		t.Fatal(err)
	}
	ctx := context.WithValue(context.Background(), mirrorLogicalKey{}, true)
	info, err := mirrorInfo(ctx, "Cloud", "season")
	if err != nil {
		t.Fatal(err)
	}
	identity := info["identity"].(string)
	root := canonicalTestDir(t)
	data := bytes.Repeat([]byte("generated episode"), 400000)
	name := "Episode.mp4"
	if err = os.WriteFile(filepath.Join(root, name), data, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = mirrorSync(ctx, "Cloud", "season", identity, root, strings.Repeat("a", 32), true); err != nil {
		t.Fatal(err)
	}
	destination := canonicalTestDir(t)
	reader, writer, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	pipe, err := openPlaybackPipe(int(writer.Fd()))
	writer.Close()
	if err != nil {
		t.Fatal(err)
	}
	pull := context.WithValue(ctx, transferOptionsKey{}, transferOptions{Playback: pipe})
	done := make(chan error, 1)
	go func() {
		_, err := mirrorSync(pull, "Cloud", "season", identity, destination, strings.Repeat("b", 32), false, 1)
		done <- err
		pipe.file.Close()
	}()
	decoder := json.NewDecoder(reader)
	var events []string
	var key string
	for decoder.More() {
		var row struct {
			Event, Name, Key, Digest string
			Size                     int64
		}
		if err = decoder.Decode(&row); err != nil {
			t.Fatal(err)
		}
		events = append(events, row.Event)
		switch row.Event {
		case "start":
			if row.Name != name || row.Size != int64(len(data)) {
				t.Fatalf("invalid start: %+v", row)
			}
			key = row.Key
			if key == "" {
				t.Fatal("memory fixture checksum not bound")
			}
			body, err := playbackRange(fmt.Sprintf(`{"key":%q,"offset":%d,"count":19}`, key, len(data)-19))
			if err != nil || body != base64.StdEncoding.EncodeToString(data[len(data)-19:]) {
				t.Fatal("seek ahead", err)
			}
		case "block":
			if len(events) == 2 {
				sum := sha256.Sum256(data[:1024*1024])
				if row.Digest != hex.EncodeToString(sum[:]) {
					t.Fatal("wrong source block")
				}
			}
		case "finished":
			if row.Name != name {
				t.Fatal("wrong published file")
			}
		}
	}
	if err = <-done; err != nil {
		t.Fatal(err)
	}
	if len(events) < 3 || events[0] != "start" || events[len(events)-1] != "finished" {
		t.Fatalf("receipts: %v", events)
	}
	if _, err = playbackRange(fmt.Sprintf(`{"key":%q,"count":10}`, key)); err == nil {
		t.Fatal("retired source admitted")
	}
}

// A backend can replace the object between opening the Put stream and an
// independent playback range. The two byte sources must not share a player
// identity after the writer discovers that they differ.
func TestPlaybackRetiresPreviewIfCopiedBytesDifferFromPinnedSource(t *testing.T) {
	ctx := context.Background()
	source, err := fs.NewFs(ctx, ":memory:transfer-video-changed")
	if err != nil {
		t.Fatal(err)
	}
	info := object.NewStaticObjectInfo("episode.mp4", time.Now(), 4, true, nil, source)
	original, err := source.Put(ctx, strings.NewReader("AAAA"), info)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = original.Remove(ctx) })
	local, err := fs.NewFs(ctx, canonicalTestDir(t))
	if err != nil {
		t.Fatal(err)
	}
	reader, writer, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	defer writer.Close()
	observed := observePlayback(local, &playbackPipe{file: writer})
	partial, err := observed.Put(ctx, strings.NewReader("BBBB"), fs.NewOverrideRemote(original, "episode.mp4.partial"))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = observed.Features().Move(ctx, partial, "episode.mp4"); err != nil {
		t.Fatal(err)
	}
	decoder := json.NewDecoder(reader)
	for _, event := range []string{"start", "failed", "finished"} {
		var record struct{ Event, Key string }
		if err = decoder.Decode(&record); err != nil {
			t.Fatal(err)
		}
		if record.Event != event || (event == "start" && record.Key == "") {
			t.Fatalf("expected %s receipt, got %s", event, record.Event)
		}
	}
}
