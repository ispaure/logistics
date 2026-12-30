// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"context"
	"errors"
	"os"
	"path"
	"path/filepath"
	"strings"

	"github.com/rclone/rclone/fs"
	"github.com/rclone/rclone/fs/accounting"
	"github.com/rclone/rclone/fs/filter"
	"github.com/rclone/rclone/fs/operations"
)

// An upload is never a mirror. Admit just the selected tree and copy each
// member without pruning siblings. An interrupted upload may leave a partial tree.
func uploadItem(ctx context.Context, req bridgeRequest) (int64, error) {
	if !req.Push || req.Download || req.Path == "" || !validPath(req.Path) || path.Clean(req.Path) != req.Path ||
		len(req.Run) != 32 || strings.Trim(req.Run, "0123456789abcdef") != "" {
		return 0, errors.New("invalid selected upload")
	}
	identity, err := connectionIdentity(req.Remote)
	if err != nil || identity != req.Identity {
		return 0, errors.New("upload connection changed")
	}
	source := req.LocalPath
	resolved, err := filepath.EvalSymlinks(source)
	if err != nil || !filepath.IsAbs(source) || resolved != source || source == filepath.Dir(source) ||
		filepath.Base(source) != path.Base(req.Path) {
		return 0, errors.New("choose an unlinked upload source")
	}
	ctx = context.WithValue(ctx, mirrorLogicalKey{}, true)
	ctx, config := fs.AddConfig(ctx)
	config.Immutable, config.DryRun, config.TrackRenames = true, false, false
	config.BackupDir, config.Suffix = "", ""
	rules, err := filter.NewFilter(nil)
	if err != nil {
		return 0, err
	}
	ctx = filter.ReplaceConfig(ctx, rules)
	ctx = accounting.WithStatsGroup(ctx, req.Run)
	stats := accounting.Stats(ctx)
	defer stats.ResetCounters()
	mirrorPhase(req.Run, "Checking upload", 0)
	defer observeItemTransfer(req.Run, stats)()

	var names []string
	var info []os.FileInfo
	parent := filepath.Dir(source)
	err = filepath.WalkDir(source, func(filename string, entry os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if err = ctx.Err(); err != nil {
			return err
		}
		name, err := filepath.Rel(parent, filename)
		if err != nil {
			return err
		}
		name = filepath.ToSlash(name)
		meta, err := entry.Info()
		if err != nil {
			return err
		}
		if !validPath(name) || len(names) >= 10000 || strings.Count(name, "/") > 101 ||
			(!meta.Mode().IsRegular() && !meta.IsDir()) || filename == source && meta.IsDir() != req.Directory {
			return errors.New("upload contains an unsupported or changed item")
		}
		names, info = append(names, name), append(info, meta)
		return nil
	})
	if err != nil {
		return 0, err
	}
	local, err := fs.NewFs(ctx, parent)
	if err != nil {
		return 0, err
	}
	root := path.Dir(req.Path)
	if root == "." {
		root = ""
	}
	dst, err := remoteRootFs(ctx, req.Remote, root)
	if err != nil {
		return 0, err
	}
	entries, err := dst.List(ctx, "")
	if err != nil {
		return 0, err
	}
	for _, entry := range entries {
		if strings.EqualFold(entry.Remote(), path.Base(req.Path)) {
			return 0, errors.New("destination exists; choose another folder or rename the source")
		}
	}
	mirrorPhase(req.Run, "Uploading", 0)
	for i, name := range names {
		if err := ctx.Err(); err != nil {
			return 0, err
		}
		filename := filepath.Join(parent, filepath.FromSlash(name))
		current, err := os.Lstat(filename)
		if err != nil || !os.SameFile(info[i], current) || current.Size() != info[i].Size() ||
			!current.ModTime().Equal(info[i].ModTime()) {
			return 0, errors.New("upload source changed")
		}
		if current.IsDir() {
			err = dst.Mkdir(ctx, name)
		} else {
			err = operations.CopyFile(ctx, dst, local, name, name)
		}
		if err != nil {
			return 0, err
		}
	}
	return stats.GetTransfers(), nil
}
