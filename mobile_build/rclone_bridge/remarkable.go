// Tablet transport. Every authenticated request checks the session pin.
// Sends are create-only: a fresh UUID, a guarded parent and a detached publish job.
package main

import (
	"bytes"
	"context"
	_ "embed"
	"errors"
	"io"
	"net"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"
	"golang.org/x/sys/unix"
)

// Metadata listings stay in memory. Notebook archives stream through pipes:
// up to 256 MiB of expanded members plus tar overhead, which
// covers the 128 MiB compressed RMDOC limit shared with desktop sends.
const tabletLimit = 16 << 20
const tabletStreamLimit = 320 << 20
const tabletStore = "cd /home/root/.local/share/remarkable/xochitl || exit 1\n"
const tabletList = `set -- ./*.metadata
if [ -e "$1" ] || [ -L "$1" ]; then exec tar --no-recursion -cf - "$@"; fi`

var tabletID = regexp.MustCompile("^[a-fA-F0-9]{8}(-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}$")
var tabletHost = regexp.MustCompile("^[a-zA-Z0-9][a-zA-Z0-9.:-]{0,252}$")
var fingerprintObserved = errors.New("tablet fingerprint observed")

// Closing the Python-owned socket peer retires this request, including pending
// authentication. Each request owns its monitor independently across scenes.
func scopedTabletRead(parent context.Context, action string, req bridgeRequest) (any, error) {
	if req.FD < 3 {
		return nil, errors.New("Missing tablet session handle.")
	}
	duplicate, err := unix.Dup(req.FD)
	if err != nil {
		return nil, err
	}
	file := os.NewFile(uintptr(duplicate), "tablet-session")
	signal, err := net.FileConn(file)
	file.Close()
	if err != nil {
		return nil, err
	}
	defer signal.Close()
	// A transfer can have waited for bridge admission after disconnect.
	polls := []unix.PollFd{{Fd: int32(req.FD), Events: unix.POLLIN}}
	n, err := unix.Poll(polls, 0)
	if err != nil || n != 0 {
		return nil, errors.New("The tablet session ended.")
	}
	ctx, cancel := context.WithCancel(parent)
	defer cancel()
	go func() { defer recoverQuietly(); var b [1]byte; signal.Read(b[:]); cancel() }()
	return tabletRead(ctx, action, req)
}

func tabletRead(ctx context.Context, action string, req bridgeRequest) (any, error) {
	port, err := strconv.Atoi(req.Port)
	if !tabletHost.MatchString(req.Host) || err != nil || port < 1 || port > 65535 {
		return nil, errors.New("Enter a tablet hostname or IP address and a port between 1 and 65535.")
	}
	command := tabletList
	var stdin io.Reader
	var sink *os.File
	switch action {
	case "remarkable_stage", "remarkable_send", "remarkable_send_status":
		command, err = tabletTransferCommand(action, req)
		if err != nil {
			return nil, err
		}
		if action == "remarkable_stage" {
			source, err := tabletFile(req.InputFD)
			if err != nil {
				return nil, err
			}
			defer source.Close()
			stdin = io.LimitReader(source, tabletStreamLimit)
		}
	case "remarkable_get":
		if req.OutputFD != 0 {
			file, err := tabletFile(req.OutputFD)
			if err != nil {
				return nil, err
			}
			defer file.Close()
			sink = file
		}

	}
	if action == "remarkable_get" {
		if !tabletID.MatchString(req.ID) {
			return nil, errors.New("Invalid notebook ID.")
		}
		command = "identity='" + req.ID + `'
[ -f "$identity.metadata" ] && [ -f "$identity.content" ] || exit 1
set --
for item in "$identity" "$identity".*; do
    if [ -e "$item" ]; then set -- "$@" "$item"; fi
done
exec tar -cf - "$@"`
	}
	probe := action == "remarkable_probe"
	if !probe && req.Expected == "" {
		return nil, errors.New("Verify the tablet's SSH fingerprint before connecting.")
	}
	address := net.JoinHostPort(req.Host, req.Port)
	dialer := net.Dialer{Timeout: 10 * time.Second}
	conn, err := dialer.DialContext(ctx, "tcp", address)
	if err != nil {
		return nil, errors.New("Could not reach the tablet. Check the address and network connection.")
	}
	defer conn.Close()
	stop := context.AfterFunc(ctx, func() { conn.Close() })
	defer stop()
	var fingerprint string
	config := ssh.ClientConfig{User: "root", HostKeyCallback: func(_ string, _ net.Addr, key ssh.PublicKey) error {
		fingerprint = ssh.FingerprintSHA256(key)
		if probe {
			return fingerprintObserved
		}
		if fingerprint != req.Expected {
			return errors.New("SSH host key changed")
		}
		return nil
	}}
	if !probe {
		config.Auth = []ssh.AuthMethod{ssh.Password(req.Password)}
	}
	transport, chans, reqs, err := ssh.NewClientConn(conn, address, &config)
	if err != nil {
		if probe && errors.Is(err, fingerprintObserved) {
			return fingerprint, nil
		}
		if fingerprint != "" && fingerprint != req.Expected {
			return nil, errors.New("SSH host key changed. Verify the tablet identity before trusting it again.")
		}
		if fingerprint != "" {
			return nil, errors.New("Tablet SSH login failed. Check the root password and reconnect.")
		}
		return nil, errors.New("The tablet SSH handshake did not finish.")
	}
	client := ssh.NewClient(transport, chans, reqs)
	defer client.Close()
	session, err := client.NewSession()
	if err != nil {
		return nil, errors.New("The tablet closed the SSH session.")
	}
	defer session.Close()
	output, err := session.StdoutPipe()
	if err != nil {
		return nil, err
	}
	var problem limitedBuffer
	session.Stderr = &problem
	if stdin != nil {
		session.Stdin = stdin
	}
	if err := session.Start(tabletStore + command); err != nil {
		return nil, errors.New("The tablet refused the request.")
	}
	var data []byte
	var written int64
	if sink != nil {
		written, err = io.Copy(sink, io.LimitReader(output, tabletStreamLimit+1))
		if err != nil {
			return nil, errors.New("The tablet connection was interrupted.")
		}
		if written > tabletStreamLimit {
			return nil, errors.New("The notebook exceeds the mobile retrieval limit.")
		}
	} else {
		data, err = io.ReadAll(io.LimitReader(output, tabletLimit+1))
		if err != nil {
			return nil, errors.New("The tablet connection was interrupted.")
		}
		if len(data) > tabletLimit {
			return nil, errors.New("The tablet response exceeds the mobile 16 MiB listing limit.")
		}
	}
	if err := session.Wait(); err != nil {
		var exit *ssh.ExitError
		if errors.As(err, &exit) && exit.ExitStatus() == tabletRefused {
			if message := strings.TrimSpace(problem.String()); message != "" {
				return nil, errors.New(message)
			}
		}
		if action == "remarkable_send" {
			return nil, errors.New("The tablet did not confirm the send. Check Send Status before sending again.")
		}
		return nil, errors.New("Could not finish reading the tablet store. Reconnect and try again.")
	}
	if action == "remarkable_stage" || action == "remarkable_send" || action == "remarkable_send_status" {
		return strings.TrimSpace(string(data)), nil
	}
	if sink != nil {
		return written, nil
	}
	return data, nil // JSON encodes the bounded byte slice as base64.
}

// tabletFile duplicates a caller-owned pipe end. Notebook bytes stream
// between SSH and Python without touching storage; Python keeps the original.
func tabletFile(fd int) (*os.File, error) {
	if fd < 3 {
		return nil, errors.New("Missing notebook transfer stream.")
	}
	duplicate, err := unix.Dup(fd)
	if err != nil {
		return nil, err
	}
	file := os.NewFile(uintptr(duplicate), "tablet-transfer")
	info, err := file.Stat()
	if err != nil || info.Mode()&os.ModeNamedPipe == 0 {
		file.Close()
		return nil, errors.New("The notebook transfer stream has the wrong type.")
	}
	return file, nil
}

// Exit status 3 carries one user-facing refusal line on stderr.
const tabletRefused = 3

type limitedBuffer struct{ bytes.Buffer }

func (b *limitedBuffer) Write(p []byte) (int, error) {
	if room := 4096 - b.Len(); room > 0 {
		b.Buffer.Write(p[:min(len(p), room)])
	}
	return len(p), nil
}

//go:embed tablet_transfer.sh
var tabletTransfer string

func tabletTransferCommand(action string, req bridgeRequest) (string, error) {
	invalid := errors.New("Invalid notebook transfer or destination.")
	if !tabletID.MatchString(req.ID) || (req.Path != "" && !tabletID.MatchString(req.Path)) {
		return "", invalid
	}
	batch, ids, mode := req.ID, req.ID, "status"
	switch action {
	case "remarkable_stage":
		if !tabletID.MatchString(req.Run) {
			return "", invalid
		}
		batch, mode = req.Run, "stage"
	case "remarkable_send":
		group := strings.Split(req.Data, " ")
		if len(group) > 1024 || group[0] != req.ID || req.InputFD != 0 {
			return "", invalid
		}
		seen := make(map[string]bool, len(group))
		for _, id := range group {
			if !tabletID.MatchString(id) || seen[id] {
				return "", invalid
			}
			seen[id] = true
		}
		ids, mode = req.Data, "publish"
	case "remarkable_send_status":
	default:
		return "", invalid
	}
	return "action='" + mode + "'\nbatch='" + batch + "'\nid='" + req.ID +
		"'\nparent='" + req.Path + "'\nids='" + ids + "'\n" + tabletTransfer, nil
}
