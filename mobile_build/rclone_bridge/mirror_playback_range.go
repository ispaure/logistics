// Copyright (c) 2026 Marc-Andre Voyer
// SPDX-License-Identifier: MIT

package main

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"io"
	"sync"
	"time"

	"github.com/rclone/rclone/fs"
	"github.com/rclone/rclone/fs/hash"
)

// Only a live writer can issue this capability. It admits a read of its
// captured source object while the transfer still owns the credential scope.
var playbackSources sync.Map

type playbackSource struct {
	ctx      context.Context
	root     fs.Fs
	name     string
	size     int64
	kind     hash.Type
	checksum string
	mu       sync.RWMutex
}

func capturePlayback(ctx context.Context, src fs.ObjectInfo) (string, *playbackSource, func()) {
	root, ok := src.Fs().(fs.Fs)
	if !ok || root.Features().SlowHash {
		return "", nil, func() {}
	}
	for _, kind := range []hash.Type{hash.SHA256, hash.SHA1, hash.MD5} {
		if !root.Hashes().Contains(kind) {
			continue
		}
		sum, err := src.Hash(ctx, kind)
		if err != nil || sum == "" {
			continue
		}
		scope, stop := context.WithCancel(ctx)
		source := &playbackSource{ctx: scope, root: root, name: src.Remote(), size: src.Size(), kind: kind, checksum: sum}
		key := rand.Text()
		playbackSources.Store(key, source)
		return key, source, func() {
			playbackSources.Delete(key)
			stop()
			source.mu.Lock()
			source.mu.Unlock()
		}
	}
	return "", nil, func() {}
}

func (s *playbackSource) object(ctx context.Context) (fs.Object, error) {
	obj, err := s.root.NewObject(ctx, s.name)
	if err != nil {
		return nil, err
	}
	sum, err := obj.Hash(ctx, s.kind)
	if err != nil || sum != s.checksum || obj.Size() != s.size {
		return nil, errors.New("transfer video source changed")
	}
	return obj, nil
}

func playbackRange(input string) (any, error) {
	r, err := decodeRequest("mirror_playback_range", input)
	if err != nil {
		return nil, err
	}
	value, ok := playbackSources.Load(r.Key)
	if !ok {
		return nil, errors.New("transfer video source retired")
	}
	s := value.(*playbackSource)
	s.mu.RLock()
	defer s.mu.RUnlock()
	if err := s.ctx.Err(); err != nil {
		return nil, err
	}
	if r.Offset < 0 || r.Count <= 0 || r.Count > 1024*1024 || r.Offset > s.size-int64(r.Count) {
		return nil, errors.New("invalid transfer video range")
	}
	ctx, stop := context.WithTimeout(s.ctx, 15*time.Second)
	defer stop()
	obj, err := s.object(ctx)
	if err != nil {
		return nil, err
	}
	reader, err := obj.Open(ctx, &fs.RangeOption{Start: r.Offset, End: r.Offset + int64(r.Count) - 1})
	if err != nil {
		return nil, err
	}
	defer reader.Close()
	data := make([]byte, r.Count)
	if _, err = io.ReadFull(reader, data); err != nil {
		return nil, err
	}
	if _, err = s.object(ctx); err != nil {
		return nil, err
	}
	if err = ctx.Err(); err != nil {
		return nil, err
	}
	return base64.StdEncoding.EncodeToString(data), nil
}
