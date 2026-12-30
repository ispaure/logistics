// TEST_STAGE = TestStage.REGRESSION
// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package main

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestUploadItemNeverMirrorsOrOverwrites(t *testing.T) {
	clearSession()
	t.Cleanup(clearSession)
	if _, err := importPackage(cryptPackage(t, "Cloud:upload-crypt"), ""); err != nil {
		t.Fatal(err)
	}
	ctx := context.WithValue(context.Background(), mirrorLogicalKey{}, true)
	id, _ := connectionIdentity("Cloud")
	dst, err := remoteRootFs(ctx, "Cloud", "upload-test")
	if err != nil {
		t.Fatal(err)
	}
	if err = dst.Mkdir(ctx, "unrelated"); err != nil {
		t.Fatal(err)
	}
	base := canonicalTestDir(t)
	folder := filepath.Join(base, "nested")
	if err = os.MkdirAll(filepath.Join(folder, "empty"), 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(folder, "file.txt"), []byte("test"), 0600); err != nil {
		t.Fatal(err)
	}
	req := bridgeRequest{Remote: "Cloud", Identity: id, Run: strings.Repeat("b", 32), Push: true, Directory: true, Path: "upload-test/nested", LocalPath: folder}
	run := func(ok bool) {
		t.Helper()
		payload, _ := json.Marshal(req)
		var reply struct {
			OK    bool
			Error string
		}
		if err := json.Unmarshal([]byte(dispatch("upload_item", string(payload))), &reply); err != nil || reply.OK != ok {
			t.Fatalf("upload %v %v %+v", ok, err, reply)
		}
	}
	run(true)
	run(false)
	req.LocalPath, req.Path, req.Directory = filepath.Join(folder, "file.txt"), "upload-test/file.txt", false
	run(true)
	run(false)
	for _, name := range []string{"file.txt", "nested/file.txt"} {
		if obj, err := dst.NewObject(ctx, name); err != nil || obj.Size() != 4 {
			t.Fatalf("missing %s %v", name, err)
		}
	}
	for _, name := range []string{"unrelated", "nested/empty"} {
		if _, err := dst.List(ctx, name); err != nil {
			t.Fatal(err)
		}
	}
	req.Identity = "wrong"
	run(false)
	req.Identity = id
	req.LocalPath, req.Path = filepath.Join(base, "linked"), "upload-test/linked"
	if err = os.Symlink(filepath.Join(folder, "file.txt"), req.LocalPath); err == nil {
		run(false)
	}
}
