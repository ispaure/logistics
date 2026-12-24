// Crashes and recovered panics that name no content.

// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"errors"
	"runtime/debug"
)

// errWorkerFailed stands in for a recovered panic: its value can quote remote paths and names.
var errWorkerFailed = errors.New("A background rclone operation failed.")

func init() {
	// Android sends a crashing process's output to the system log. A crash still prints its
	// panic, but no goroutine stacks, whose arguments can be content.
	debug.SetTraceback("none")
}

// recoverQuietly ends a goroutine's panic without printing it. Deferred first in each
// goroutine the bridge starts, so a failure there stops that work instead of the app.
func recoverQuietly() {
	_ = recover()
}
