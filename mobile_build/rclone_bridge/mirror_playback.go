// Copyright (c) 2026 Marc-Andre Voyer
// SPDX-License-Identifier: MIT

package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"

	"github.com/rclone/rclone/fs"
	"github.com/rclone/rclone/fs/hash"
	"golang.org/x/sys/unix"
)

// The host owns the other end of this anonymous pipe for exactly one sync.
// Writes contain metadata and source block digests, never file contents.
type playbackPipe struct {
	sync.Mutex
	file *os.File
	next int
}

func openPlaybackPipe(fd int) (*playbackPipe, error) {
	if fd < 3 {
		return nil, errors.New("invalid transfer receipt descriptor")
	}
	duplicate, err := unix.FcntlInt(uintptr(fd), unix.F_DUPFD_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	file := os.NewFile(uintptr(duplicate), "transfer-receipts")
	info, err := file.Stat()
	if err != nil || info.Mode()&os.ModeNamedPipe == 0 {
		file.Close()
		return nil, errors.New("transfer receipts require a pipe")
	}
	return &playbackPipe{file: file}, nil
}

func (p *playbackPipe) emit(row map[string]any) {
	p.Lock()
	defer p.Unlock()
	// Preview is advisory. A retired observer cannot fail the copy.
	_ = json.NewEncoder(p.file).Encode(row)
}

type playbackFS struct {
	fs.Fs
	features fs.Features
	pipe     *playbackPipe
	stages   sync.Map
}

func observePlayback(local fs.Fs, pipe *playbackPipe) fs.Fs {
	if pipe == nil || local.Features().Move == nil {
		return local
	}
	f := &playbackFS{Fs: local, features: *local.Features(), pipe: pipe}
	move := f.features.Move
	f.features.Move = func(ctx context.Context, src fs.Object, dest string) (fs.Object, error) {
		obj, err := move(ctx, src, dest)
		if err == nil && obj != nil {
			if _, written := f.stages.LoadAndDelete(src.Remote()); written {
				name := removableRelative(dest)
				info, e := os.Lstat(filepath.Join(f.Root(), name))
				if e == nil && info.Mode().IsRegular() {
					sys, ok := info.Sys().(*syscall.Stat_t)
					if ok {
						pipe.emit(map[string]any{"event": "finished", "name": name, "size": info.Size(), "ino": sys.Ino, "dev": sys.Dev, "mtime": info.ModTime().UnixNano()})
					}
				}
			}
		}
		return obj, err
	}
	if open := f.features.OpenWriterAt; open != nil {
		f.features.OpenWriterAt = func(ctx context.Context, remote string, size int64) (fs.WriterAtCloser, error) {
			w, err := open(ctx, remote, size)
			if err == nil {
				f.stages.Store(remote, true)
			}
			return w, err
		}
	}
	return f
}

func (f *playbackFS) Features() *fs.Features { return &f.features }

func (f *playbackFS) Put(ctx context.Context, in io.Reader, src fs.ObjectInfo, opts ...fs.OpenOption) (fs.Object, error) {
	stage := src.Remote()
	original, ok := src.(*fs.OverrideRemote)
	if !ok || stage == original.ObjectInfo.Remote() {
		return f.Fs.Put(ctx, in, src, opts...)
	}
	name := removableRelative(original.ObjectInfo.Remote())
	f.stages.Store(stage, true)
	if !strings.EqualFold(filepath.Ext(name), ".mp4") || src.Size() <= 0 {
		return f.Fs.Put(ctx, in, src, opts...)
	}
	f.pipe.Lock()
	f.pipe.next++
	id := f.pipe.next
	f.pipe.Unlock()
	key, revision, release := capturePlayback(ctx, original.ObjectInfo)
	defer release()
	f.pipe.emit(map[string]any{"event": "start", "key": key, "id": id, "stage": removableRelative(stage), "name": name, "size": src.Size()})
	blocks := &playbackDigest{pipe: f.pipe, id: id}
	var writer io.Writer = blocks
	var checksum *hash.MultiHasher
	if revision != nil {
		// The range capability pins the original checksum. Bind the final
		// move to the bytes that actually passed through this Put as well.
		checksum, _ = hash.NewMultiHasherTypes(hash.NewHashSet(revision.kind))
		writer = io.MultiWriter(blocks, checksum)
	}
	obj, err := f.Fs.Put(ctx, io.TeeReader(in, writer), src, opts...)
	if err != nil || (revision != nil && checksum.Sums()[revision.kind] != revision.checksum) {
		f.pipe.emit(map[string]any{"event": "failed", "id": id})
	}
	return obj, err
}

type playbackDigest struct {
	pipe  *playbackPipe
	id    int
	block [1024 * 1024]byte
	used  int
}

func (w *playbackDigest) Write(b []byte) (int, error) {
	n := len(b)
	for len(b) > 0 {
		count := copy(w.block[w.used:], b)
		w.used += count
		b = b[count:]
		if w.used == len(w.block) {
			digest := sha256.Sum256(w.block[:])
			w.pipe.emit(map[string]any{"event": "block", "id": w.id, "digest": hex.EncodeToString(digest[:])})
			w.used = 0
		}
	}
	return n, nil
}
