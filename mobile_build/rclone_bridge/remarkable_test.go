// TEST_STAGE = TestStage.REGRESSION
package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"errors"
	"net"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
	"golang.org/x/sys/unix"
)

// This fixture can answer exactly one SSH exec request. It never runs a shell.
func fixtureTablet(t *testing.T, command string, exit uint32) (bridgeRequest, *atomic.Int32) {
	t.Helper()
	_, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	signer, err := ssh.NewSignerFromKey(private)
	if err != nil {
		t.Fatal(err)
	}
	attempts := new(atomic.Int32)
	config := &ssh.ServerConfig{PasswordCallback: func(c ssh.ConnMetadata, password []byte) (*ssh.Permissions, error) {
		attempts.Add(1)
		if c.User() == "root" && string(password) == "fixture" {
			return nil, nil
		}
		return nil, errors.New("denied")
	}}
	config.AddHostKey(signer)
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		c, err := listener.Accept()
		if err != nil {
			return
		}
		defer c.Close()
		c.SetDeadline(time.Now().Add(5 * time.Second))
		server, channels, requests, err := ssh.NewServerConn(c, config)
		if err != nil {
			return
		}
		defer server.Close()
		go ssh.DiscardRequests(requests)
		channel, open := <-channels
		if !open {
			return
		}
		if channel.ChannelType() != "session" {
			t.Error("unexpected SSH channel")
			return
		}
		s, reqs, err := channel.Accept()
		if err != nil {
			return
		}
		defer s.Close()
		req, open := <-reqs
		if !open {
			return
		}
		var exec struct{ Command string }
		if req.Type != "exec" || ssh.Unmarshal(req.Payload, &exec) != nil ||
			exec.Command != command {
			t.Errorf("unexpected SSH command: %q", exec.Command)
			req.Reply(false, nil)
			return
		}
		req.Reply(true, nil)
		s.Write([]byte("fixture response"))
		s.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{exit}))
	}()
	t.Cleanup(func() { listener.Close(); <-done })
	host, port, _ := net.SplitHostPort(listener.Addr().String())
	return bridgeRequest{Host: host, Port: port, Expected: ssh.FingerprintSHA256(signer.PublicKey()), Password: "fixture"}, attempts
}

func TestRemarkableHostVerificationBeforePassword(t *testing.T) {
	req, attempts := fixtureTablet(t, "", 0)
	pin, err := tabletRead(context.Background(), "remarkable_probe", req)
	if err != nil || pin != req.Expected || attempts.Load() != 0 {
		t.Fatalf("probe: %v, auth attempts %d", err, attempts.Load())
	}
	req, attempts = fixtureTablet(t, "", 0)
	req.Expected = pin.(string) // new fixture, same credentials, different host key
	_, err = tabletRead(context.Background(), "remarkable_list", req)
	if err == nil || !strings.Contains(err.Error(), "host key changed") || attempts.Load() != 0 {
		t.Fatalf("changed host: %v, auth attempts %d", err, attempts.Load())
	}
	req, attempts = fixtureTablet(t, "", 0)
	req.Password = "wrong"
	_, err = tabletRead(context.Background(), "remarkable_list", req)
	if err == nil || !strings.Contains(err.Error(), "login failed") || attempts.Load() != 1 {
		t.Fatalf("failed auth: %v, attempts %d", err, attempts.Load())
	}
}

func TestRemarkableOnlyReturnsSuccessfulScopedReads(t *testing.T) {
	req, _ := fixtureTablet(t, tabletStore+tabletList, 0)
	data, err := tabletRead(context.Background(), "remarkable_list", req)
	if err != nil || string(data.([]byte)) != "fixture response" {
		t.Fatal(err)
	}
	const id = "12345678-0000-4000-8000-000000000001"
	const get = "identity='" + id + `'
[ -f "$identity.metadata" ] && [ -f "$identity.content" ] || exit 1
set --
for item in "$identity" "$identity".*; do
    if [ -e "$item" ]; then set -- "$@" "$item"; fi
done
exec tar -cf - "$@"`
	req, _ = fixtureTablet(t, tabletStore+get, 1)
	req.ID = id
	data, err = tabletRead(context.Background(), "remarkable_get", req)
	if err == nil || data != nil {
		t.Fatal("partial output admitted")
	}
	req, _ = fixtureTablet(t, tabletStore+get, 0)
	req.ID = id
	data, err = tabletRead(context.Background(), "remarkable_get", req)
	if err != nil || string(data.([]byte)) != "fixture response" {
		t.Fatal(err)
	}
	req.ID = "../other"
	_, err = tabletRead(context.Background(), "remarkable_get", req)
	if err == nil || !strings.Contains(err.Error(), "notebook ID") {
		t.Fatal(err)
	}
}

func TestRemarkableSessionHandle(t *testing.T) {
	pair, err := unix.Socketpair(unix.AF_UNIX, unix.SOCK_STREAM, 0)
	if err != nil {
		t.Fatal(err)
	}
	defer unix.Close(pair[0])
	req, _ := fixtureTablet(t, tabletStore+tabletList, 0)
	req.FD = pair[0]
	result, err := scopedTabletRead(context.Background(), "remarkable_list", req)
	if err != nil || string(result.([]byte)) != "fixture response" {
		t.Fatal(err)
	}
	// A request queued behind another operation must reject a retired session.
	unix.Close(pair[1])
	_, err = scopedTabletRead(context.Background(), "remarkable_list", req)
	if err == nil || !strings.Contains(err.Error(), "session ended") {
		t.Fatal(err)
	}
}
