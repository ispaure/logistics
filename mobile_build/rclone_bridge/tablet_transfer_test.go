// TEST_STAGE = TestStage.REGRESSION
package main

import (
	"archive/tar"
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

const firstBook = "10000000-0000-4000-8000-000000000001"
const nextBook = "10000000-0000-4000-8000-000000000002"

func TestTabletTransferArguments(t *testing.T) {
	for _, req := range []bridgeRequest{
		{ID: firstBook, Data: firstBook + " " + firstBook},
		{ID: firstBook, Data: nextBook},
		{ID: firstBook, Data: firstBook + " ../escape"},
		{ID: firstBook, Data: firstBook, Path: "bad"},
		{ID: firstBook, Data: firstBook, InputFD: 8},
	} {
		if _, err := tabletTransferCommand("remarkable_send", req); err == nil {
			t.Fatal("accepted invalid batch")
		}
	}
	if _, err := tabletTransferCommand("remarkable_stage", bridgeRequest{ID: firstBook, Run: "../outside"}); err == nil {
		t.Fatal("accepted invalid stage")
	}
}

// The ONLY service commands in this fixture are local stubs. Even the detached
// job runs under the fixture's private PATH with no access to a service manager.
func TestTabletSSHBatch(t *testing.T) {
	for _, scenario := range []string{"success", "secondMoveFails", "incomplete", "recentRestart", "newConflict", "restartFails"} {
		t.Run(scenario, func(t *testing.T) {
			base := t.TempDir()
			store := filepath.Join(base, "store")
			bin := filepath.Join(base, "bin")
			for _, dir := range []string{store, bin} {
				if err := os.Mkdir(dir, 0700); err != nil {
					t.Fatal(err)
				}
			}
			for _, name := range []string{"mkdir", "rm", "tar", "cat", "grep", "awk", "rmdir", "touch"} {
				path, err := exec.LookPath(name)
				if err != nil {
					t.Skip(name + " required")
				}
				if err = os.Symlink(path, filepath.Join(bin, name)); err != nil {
					t.Fatal(err)
				}
			}
			put := func(name, text string) {
				if err := os.WriteFile(filepath.Join(bin, name), []byte("#!/bin/sh\n"+text+"\n"), 0700); err != nil {
					t.Fatal(err)
				}
			}
			put("getconf", "echo 100")
			ticks := "100"
			if scenario == "recentRestart" {
				ticks = "99500"
			}
			stat := "991 (xochitl) S " + strings.Repeat("0 ", 18) + ticks + "\n"
			if err := os.WriteFile(filepath.Join(base, "stat"), []byte(stat), 0600); err != nil {
				t.Fatal(err)
			}
			put("sync", "exit 0")
			put("systemd-run", `while [ "$1" != "/bin/sh" ]; do shift || exit 1; done
exec "$@"`)
			put("systemctl", `case "$1" in
  show) echo 991 ;;
  is-active) [ "$3" = xochitl ] ;;
  stop|start) echo "$1" >> "$BASE/events"; if [ "$1" = start ] && [ "$CASE" = restartFails ]; then exit 1; fi ;;
  *) exit 1 ;;
esac`)
			put("mv", `case "$1" in
 ../*/*0002.metadata) if [ "$CASE" = secondMoveFails ]; then exit 1; fi ;;
esac
exec /bin/mv "$@"`)
			if err := os.WriteFile(filepath.Join(base, "uptime"), []byte("1000 0\n"), 0600); err != nil {
				t.Fatal(err)
			}
			run := func(action string, req bridgeRequest, data []byte, ok bool) string {
				t.Helper()
				source, err := tabletTransferCommand(action, req)
				if err != nil {
					t.Fatal(err)
				}
				source = strings.ReplaceAll(source, "/home/root/.local/share/remarkable/xochitl", store)
				source = strings.ReplaceAll(source, "/proc/uptime", filepath.Join(base, "uptime"))
				source = strings.ReplaceAll(source, "/proc/$pid/stat", filepath.Join(base, "stat"))
				cmd := exec.Command("/bin/sh", "-c", source)
				cmd.Dir = store
				cmd.Env = []string{"PATH=" + bin, "CASE=" + scenario, "BASE=" + base}
				cmd.Stdin = bytes.NewReader(data)
				result, err := cmd.CombinedOutput()
				if (err == nil) != ok {
					t.Fatalf("%s %s: %v %s", scenario, action, err, result)
				}
				return strings.TrimSpace(string(result))
			}
			for _, id := range []string{firstBook, nextBook} {
				var out bytes.Buffer
				tw := tar.NewWriter(&out)
				for _, suffix := range []string{".content", ".metadata", "/page.rm", ".sendcomplete"} {
					if scenario == "incomplete" && id == nextBook && suffix == ".sendcomplete" {
						break
					}
					header := &tar.Header{Name: id + suffix, Mode: 0600, Size: 1}
					if err := tw.WriteHeader(header); err != nil {
						t.Fatal(err)
					}
					if _, err := tw.Write([]byte("x")); err != nil {
						t.Fatal(err)
					}
				}
				if err := tw.Close(); err != nil {
					t.Fatal(err)
				}
				ok := scenario != "recentRestart" && (scenario != "incomplete" || id != nextBook)
				run("remarkable_stage", bridgeRequest{ID: id, Run: firstBook}, out.Bytes(), ok)
				if !ok {
					break
				}
			}
			if scenario == "newConflict" {
				if err := os.WriteFile(filepath.Join(store, nextBook+".metadata"), []byte("existing"), 0600); err != nil {
					t.Fatal(err)
				}
			}
			if scenario != "recentRestart" && scenario != "incomplete" {
				run("remarkable_send", bridgeRequest{ID: firstBook, Data: firstBook + " " + nextBook}, nil, scenario == "success")
			}
			state := run("remarkable_send_status", bridgeRequest{ID: firstBook}, nil, true)
			events, _ := os.ReadFile(filepath.Join(base, "events"))
			expected := "absent"
			if scenario == "success" {
				expected = "present"
			}
			if scenario == "restartFails" {
				expected = "uncertain"
			}
			if state != expected {
				t.Fatal(state)
			}
			shouldRestart := scenario == "success" || scenario == "secondMoveFails" || scenario == "restartFails"
			if (shouldRestart && string(events) != "stop\nstart\n") || (!shouldRestart && len(events) > 0) {
				t.Fatalf("service events %q", events)
			}
			for _, id := range []string{firstBook, nextBook} {
				for _, suffix := range []string{".content", ".metadata", "/page.rm"} {
					data, err := os.ReadFile(filepath.Join(store, id+suffix))
					if scenario == "newConflict" && id == nextBook && suffix == ".metadata" {
						if string(data) != "existing" {
							t.Fatal("existing item changed")
						}
					} else if scenario == "success" || scenario == "restartFails" {
						if err != nil || string(data) != "x" {
							t.Fatal("missing member", id, suffix)
						}
					} else if !os.IsNotExist(err) {
						t.Fatal(fmt.Sprintf("unexpected member %s%s", id, suffix))
					}
				}
			}
		})
	}
}
