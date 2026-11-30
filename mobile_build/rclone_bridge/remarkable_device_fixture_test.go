// TEST_STAGE = TestStage.EXTENDED
package main

import (
	"archive/tar"
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
)

// Opt-in peer for the installed mobile test app. Bind only to host loopback.
// The runner forwards a single guest loopback port and provides an owned folder.
func TestRemarkableLoopbackDeviceFixture(t *testing.T) {
	root := os.Getenv("LOGISTICS_TABLET_FIXTURE_DIR")
	if root == "" {
		t.Skip("requires an owned mobile fixture run")
	}
	const folder = "10000000-0000-4000-8000-000000000000"
	const child = "10000000-0000-4000-8000-000000000001"
	const book = "10000000-0000-4000-8000-000000000002"
	metadata := map[string][]byte{
		folder + ".metadata": []byte(`{"visibleName":"Work","parent":"","type":"CollectionType"}`),
		child + ".metadata":  []byte(`{"visibleName":"Drawings","parent":"` + folder + `","type":"CollectionType"}`),
		book + ".metadata":   []byte(`{"visibleName":"Fixture notebook","parent":"` + child + `","type":"DocumentType"}`),
	}
	members := map[string][]byte{book + ".metadata": metadata[book+".metadata"], book + ".content": []byte(`{"fileType":"pdf"}`),
		book + ".pdf": []byte("%PDF-fixture"), book + "/ink.rm": []byte{1, 2, 0, 99}, book + "/image.png": []byte{137, 80, 78, 71, 0}}
	pack := func(items map[string][]byte) []byte {
		var b bytes.Buffer
		writer := tar.NewWriter(&b)
		for name, data := range items {
			if err := writer.WriteHeader(&tar.Header{Name: name, Size: int64(len(data)), Mode: 0600}); err != nil {
				t.Fatal(err)
			}
			if _, err := writer.Write(data); err != nil {
				t.Fatal(err)
			}
		}
		if err := writer.Close(); err != nil {
			t.Fatal(err)
		}
		return b.Bytes()
	}
	lists, notebook := pack(metadata), pack(members)
	hashes := map[string]string{}
	for name, data := range members {
		h := sha256.Sum256(data)
		hashes[name] = hex.EncodeToString(h[:])
	}
	_, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	key, err := ssh.NewSignerFromKey(private)
	if err != nil {
		t.Fatal(err)
	}
	config := &ssh.ServerConfig{PasswordCallback: func(c ssh.ConnMetadata, password []byte) (*ssh.Permissions, error) {
		if c.User() == "root" && string(password) == "fixture" {
			return nil, nil
		}
		return nil, errors.New("fixture authentication refused")
	}}
	config.AddHostKey(key)
	listener, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	info, err := json.Marshal(map[string]any{"port": listener.Addr().(*net.TCPAddr).Port,
		"fingerprint": ssh.FingerprintSHA256(key.PublicKey()), "member_sha256": hashes})
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "peer.json"), info, 0600); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(8 * time.Minute)
	for time.Now().Before(deadline) {
		if _, err := os.Stat(filepath.Join(root, "stop")); err == nil {
			return
		}
		listener.SetDeadline(time.Now().Add(time.Second))
		conn, err := listener.Accept()
		if timeout, ok := err.(net.Error); ok && timeout.Timeout() {
			continue
		}
		if err != nil {
			t.Fatal(err)
		}
		func() {
			defer conn.Close()
			conn.SetDeadline(time.Now().Add(15 * time.Second))
			server, channels, requests, err := ssh.NewServerConn(conn, config)
			if err != nil {
				return
			}
			defer server.Close()
			go ssh.DiscardRequests(requests)
			channel, ok := <-channels
			if !ok || channel.ChannelType() != "session" {
				return
			}
			session, reqs, err := channel.Accept()
			if err != nil {
				return
			}
			defer session.Close()
			req, ok := <-reqs
			if !ok {
				return
			}
			var exec struct{ Command string }
			if req.Type != "exec" || ssh.Unmarshal(req.Payload, &exec) != nil {
				req.Reply(false, nil)
				return
			}
			var data []byte
			switch {
			case exec.Command == tabletStore+tabletList:
				data = lists
			case strings.HasPrefix(exec.Command, tabletStore+"identity='"+book+"'\n") && strings.HasSuffix(exec.Command, `exec tar -cf - "$@"`):
				data = notebook
			default:
				req.Reply(false, nil)
				return
			}
			req.Reply(true, nil)
			session.Write(data)
			session.SendRequest("exit-status", false, ssh.Marshal(struct{ Status uint32 }{0}))
		}()
	}
	t.Fatal("mobile fixture timed out without a stop signal")
}
