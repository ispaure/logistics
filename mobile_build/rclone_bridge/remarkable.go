// Read-only tablet transport. Every authenticated request checks the session pin.
package main

import (
	"context"
	"errors"
	"io"
	"net"
	"os"
	"regexp"
	"strconv"
	"time"

	"golang.org/x/crypto/ssh"
	"golang.org/x/sys/unix"
)

const tabletLimit = 16 << 20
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
	go func() { var b [1]byte; signal.Read(b[:]); cancel() }()
	return tabletRead(ctx, action, req)
}

func tabletRead(ctx context.Context, action string, req bridgeRequest) (any, error) {
	port, err := strconv.Atoi(req.Port)
	if !tabletHost.MatchString(req.Host) || err != nil || port < 1 || port > 65535 {
		return nil, errors.New("Enter a tablet hostname or IP address and a port between 1 and 65535.")
	}
	command := tabletList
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
	if err := session.Start(tabletStore + command); err != nil {
		return nil, errors.New("The tablet refused the read request.")
	}
	data, err := io.ReadAll(io.LimitReader(output, tabletLimit+1))
	if err != nil {
		return nil, errors.New("The tablet read was interrupted.")
	}
	if len(data) > tabletLimit {
		return nil, errors.New("The tablet response exceeds the mobile 16 MiB retrieval limit.")
	}
	if err := session.Wait(); err != nil {
		return nil, errors.New("Could not finish reading the tablet store. Reconnect and try again.")
	}
	return data, nil // JSON encodes the bounded byte slice as base64.
}
