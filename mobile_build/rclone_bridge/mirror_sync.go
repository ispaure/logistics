// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"

	_ "github.com/rclone/rclone/backend/local"
	"github.com/rclone/rclone/fs"
	"github.com/rclone/rclone/fs/accounting"
	"github.com/rclone/rclone/fs/filter"
	"github.com/rclone/rclone/fs/operations"
	"github.com/rclone/rclone/fs/rc"
	rclonesync "github.com/rclone/rclone/fs/sync"
	"github.com/rclone/rclone/lib/encoder"
)

const mirrorTransferConcurrency = 10

type transferOptionsKey struct{}
type transferOptions struct {
	Playback     *playbackPipe
	TrackRenames bool
	Excludes     []string
	CleanupPaths []string
}

// Run the same rclone Sync routine as the CLI, inside the app rather than a
// child process. Only admitted connections and a host-validated private folder
// are accepted. LocalCrypt selects its backing ciphertext scope; Local uses
// the crypt filesystem's logical names and automatic encryption/decryption.
func mirrorSync(ctx context.Context, name, p, identity, localPath, run string, push bool, bandwidth ...int) (int64, error) {
	limit := 0
	if len(bandwidth) > 0 {
		limit = bandwidth[0]
	}
	return mirrorRun(ctx, name, p, identity, localPath, run, push, limit, nil)
}

func mirrorRun(ctx context.Context, name, p, identity, localPath, run string, push bool, bandwidth int, review *comparison) (int64, error) {
	if bandwidth < 0 {
		return 0, errors.New("bandwidth limit must be a positive number of MB/s")
	}
	if len(run) != 32 || strings.Trim(run, "0123456789abcdef") != "" {
		return 0, errors.New("invalid sync transaction")
	}
	_, root, cipher, _, err := mirrorConnection(ctx, name, identity)
	if err != nil {
		return 0, err
	}
	if _, err = mirrorPlain(cipher, p, true); err != nil {
		return 0, err
	}
	if !filepath.IsAbs(localPath) || filepath.Clean(localPath) != localPath {
		return 0, errors.New("sync requires a private absolute directory")
	}
	info, statErr := os.Stat(localPath)
	missing := os.IsNotExist(statErr)
	if statErr != nil && !(review != nil && missing && !push) {
		return 0, fmt.Errorf("checking local sync storage: %w", statErr)
	}
	if statErr == nil && !info.IsDir() {
		return 0, errors.New("sync requires a private directory")
	}
	// Review of a new destination is read-only, including no mkdir.
	resolved, err := filepath.EvalSymlinks(localPath)
	if !(review != nil && missing && !push) && (err != nil || resolved != localPath) {
		return 0, errors.New("linked sync storage is not supported")
	}
	readablePull := !push && cipher == nil
	if !missing && !readablePull {
		if review == nil {
			mirrorPhase(run, "Inspecting local transfer storage", 0)
		}
		err = filepath.WalkDir(localPath, mirrorStorageCheck(ctx, localPath, cipher == nil, push))
		if err != nil {
			return 0, fmt.Errorf("checking local sync storage: %w", err)
		}
	}
	remoteName := name
	remoteRoot := p
	if cipher != nil {
		_, backing, _, _, e := cryptConnection(name)
		if e != nil {
			return 0, e
		}
		remoteName = backing
		remoteRoot = path.Join(root, p)
	}
	if remoteRoot == "." {
		remoteRoot = ""
	}
	ctx, config := fs.AddConfig(ctx)
	opts, _ := ctx.Value(transferOptionsKey{}).(transferOptions)
	config.TrackRenames = opts.TrackRenames
	rules, filterErr := filter.NewFilter(nil)
	if filterErr != nil {
		return 0, filterErr
	}
	ctx = filter.ReplaceConfig(ctx, rules)
	// Preserve interrupted selected downloads on Pull and keep their bytes off Push.
	partial := ".logistics-" + strings.Repeat("[0-9a-f]", 32) + ".00000000.partial"
	for _, pattern := range []string{partial, partial + "/**", removableRecoveryFolder, removableRecoveryFolder + "/**"} {
		if err := rules.AddRule("- " + pattern); err != nil {
			return 0, err
		}
	}
	if len(opts.Excludes) > 200 {
		return 0, errors.New("use at most 200 exclusions")
	}
	if push {
		for _, pattern := range opts.Excludes {
			if len(pattern) > 1024 || strings.ContainsAny(pattern, "\r\n\x00") {
				return 0, errors.New("invalid exclusion pattern")
			}
			if err := rules.AddRule("- " + pattern); err != nil {
				return 0, err
			}
		}
	}
	if bandwidth > 0 && review == nil {
		if err := config.BwLimit.Set(strconv.Itoa(bandwidth) + "M"); err != nil {
			return 0, err
		}
		accounting.TokenBucket.StartTokenBucket(ctx)
		defer accounting.TokenBucket.SetBwLimit(fs.BwPair{})
	}
	config.BackupDir = ""
	config.Suffix = ""
	config.DryRun = review != nil
	if readablePull {
		config.Links = false
	}
	config.MaxStatsGroups = 8
	config.Transfers = mirrorTransferConcurrency
	removablePull := !push && androidRemovablePath(runtime.GOOS, localPath)
	guardSD := removablePull && review == nil
	if removablePull {
		configureRemovablePull(config, readablePull, guardSD)
	}
	if review != nil {
		ctx = operations.WithLogger(ctx, review.logger(cipher))
	}
	ctx = accounting.WithStatsGroup(ctx, run)
	stats := accounting.Stats(ctx)
	defer stats.ResetCounters()
	clearStaleFilesystemCache()
	online, err := remoteRootFs(ctx, remoteName, remoteRoot)
	if err != nil {
		return 0, err
	}
	localRoot := localPath
	var localOptions []string
	if readablePull {
		localOptions = append(localOptions, "copy_links=false", "skip_links=true", "links=false",
			"encoding="+strconv.Quote(encoder.OS.String()))
	} else if cipher == nil {
		localOptions = append(localOptions, "copy_links=true")
	}
	if guardSD {
		localOptions = append(localOptions, "no_preallocate=true")
	}
	if len(localOptions) != 0 {
		localRoot = ":local," + strings.Join(localOptions, ",") + ":" + localPath
	}
	local, err := fs.NewFs(ctx, localRoot)
	if err != nil {
		return 0, err
	}
	if readablePull {
		local = newReadablePullFS(local, missing)
	}
	var sd *removablePullFS
	if guardSD {
		sd = newRemovablePullFS(local)
		local = sd
	}
	if readablePull && review == nil {
		local = observePlayback(local, opts.Playback)
	}
	source, destination := online, local
	if push {
		source, destination = local, online
	}
	mirrorPhase(run, "Discovering / checking files", 0)
	done := make(chan struct{})
	stopped := make(chan struct{})
	defer func() {
		close(done)
		<-stopped
		mirrorSyncStats(run, stats)
	}()
	go func() {
		defer close(stopped)
		defer recoverQuietly()
		ticker := time.NewTicker(200 * time.Millisecond)
		defer ticker.Stop()
		for {
			select {
			case <-done:
				return
			case <-ticker.C:
				mirrorSyncStats(run, stats)
			}
		}
	}()
	syncAttempt := func() error {
		if sd != nil {
			if err := sd.recover(ctx); err != nil {
				return err
			}
		}
		return rclonesync.Sync(ctx, destination, source, true)
	}
	if review != nil {
		syncAttempt = review.attempt(syncAttempt)
	}
	err = syncWithRetries(ctx, run, stats, syncAttempt)
	if err != nil {
		return 0, err
	}
	return stats.GetTransfers(), nil
}

func mirrorSyncStats(run string, stats *accounting.StatsInfo) {
	values, err := stats.RemoteStats(false)
	if err != nil {
		return
	}
	transfers, _ := values["transferring"].([]rc.Params)
	mirrorProgressState.Lock()
	defer mirrorProgressState.Unlock()
	if mirrorProgressState.Run != run {
		return
	}
	mirrorProgressState.Done = values["bytes"].(int64)
	mirrorProgressState.Total = values["totalBytes"].(int64)
	mirrorProgressState.Files = values["transfers"].(int64)
	mirrorProgressState.TotalFiles = values["totalTransfers"].(int64)
	// rclone increments these counters before calling the backend's remove.
	mirrorProgressState.FileDeleteAttempts = values["deletes"].(int64)
	mirrorProgressState.FolderRemovalAttempts = values["deletedDirs"].(int64)
	mirrorProgressState.Checks = values["checks"].(int64)
	mirrorProgressState.Listed = values["listed"].(int64)
	mirrorProgressState.Active = int64(len(transfers))
	mirrorProgressState.ActiveFiles = boundedActiveTransfers(transfers)
	mirrorProgressState.Phase = "Discovering / checking files"
	if len(transfers) > 0 {
		mirrorProgressState.Phase = "Transferring"
	} else if mirrorProgressState.FileDeleteAttempts > 0 || mirrorProgressState.FolderRemovalAttempts > 0 {
		mirrorProgressState.Phase = "Removing destination entries"
	} else if mirrorProgressState.Files > 0 {
		mirrorProgressState.Phase = "Checking / finishing sync"
	}
}

// Include every worker's live row while keeping progress independent of job size.
func boundedActiveTransfers(transfers []rc.Params) []activeTransfer {
	rows := make([]activeTransfer, 0, min(len(transfers), mirrorTransferConcurrency))
	for _, entry := range transfers {
		name, ok := entry["name"].(string)
		if !ok || name == "" || len(name) > 4096 {
			continue
		}
		done, _ := entry["bytes"].(int64)
		size, _ := entry["size"].(int64)
		if done < 0 {
			done = 0
		}
		if size < 0 {
			size = 0
		}
		rows = append(rows, activeTransfer{Name: name, Bytes: done, Size: size})
		if len(rows) == mirrorTransferConcurrency {
			break
		}
	}
	return rows
}
