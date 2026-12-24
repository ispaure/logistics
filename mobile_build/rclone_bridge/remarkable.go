// Tablet transport. Every authenticated request checks the session pin.
// Sends are create-only: a fresh UUID, a guarded parent and a detached publish job.
package main

import (
	"bytes"
	"context"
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
	case "remarkable_send":
		if !tabletID.MatchString(req.ID) || (req.Path != "" && !tabletID.MatchString(req.Path)) {
			return nil, errors.New("Invalid notebook or folder ID.")
		}
		// A pipe keeps decrypted notebooks out of storage; the tablet script
		// refuses a truncated or oversized archive.
		source, err := tabletFile(req.InputFD)
		if err != nil {
			return nil, err
		}
		defer source.Close()
		stdin = io.LimitReader(source, tabletStreamLimit)
		command = tabletSendCommand(req.ID, req.Path)
	case "remarkable_get":
		if req.OutputFD != 0 {
			file, err := tabletFile(req.OutputFD)
			if err != nil {
				return nil, err
			}
			defer file.Close()
			sink = file
		}
	case "remarkable_send_status":
		if !tabletID.MatchString(req.ID) {
			return nil, errors.New("Invalid notebook ID.")
		}
		command = tabletStatusCommand(req.ID)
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
	if action == "remarkable_send" || action == "remarkable_send_status" {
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

// The guard and publish logic share one script so the detached job rechecks
// what the session checked before Xochitl stops. IDs are validated hex UUIDs.
const tabletSendGuard = `fail() { printf '%s\n' "$1" >&2; exit 3; }
absent() {
    for item in "$identity" "$identity".*; do
        if [ -e "$item" ] || [ -L "$item" ]; then return 1; fi
    done
}
folder() {
    [ -z "$parent" ] && return 0
    [ -f "$parent.metadata" ] && [ ! -L "$parent.metadata" ] || return 1
    grep -q '"type"[[:space:]]*:[[:space:]]*"CollectionType"' "$parent.metadata" || return 1
    ! grep -q '"deleted"[[:space:]]*:[[:space:]]*true' "$parent.metadata"
}
`

func tabletSendCommand(identity, parent string) string {
	return "identity='" + identity + "'\nparent='" + parent + "'\n" + tabletSendGuard + `stage=".logistics-send-$identity"
unit="logistics-send-$identity"
absent || fail 'The notebook ID already exists on the tablet. Send again for a new copy.'
folder || fail 'The destination folder changed or was removed. Refresh and choose a folder again.'
[ ! -e "$stage" ] || fail 'A send with this ID is pending. Check Send Status.'
[ "$(systemctl is-active xochitl)" = active ] || fail 'The tablet interface is not running. Restart the tablet and try again.'
since=$(systemctl show -p ActiveEnterTimestampMonotonic --value xochitl)
awk -v since="$since" '{ exit !(since > 0 && $1 * 1000000 - since >= 120000000) }' /proc/uptime ||
    fail 'The tablet interface restarted less than two minutes ago. Wait, then send again.'
command -v systemd-run >/dev/null || fail 'This tablet firmware has no systemd-run.'
mkdir -m 700 "$stage" "$stage/files" || fail 'Could not prepare the tablet for the send.'
cat > "$stage/payload.tar" || { rm -rf "$stage"; fail 'The notebook did not arrive intact. Nothing was published.'; }
if tar -tf "$stage/payload.tar" | grep -q -E '^/|(^|/)[.][.](/|$)'; then
    rm -rf "$stage"; fail 'The notebook archive had unsafe member paths. Nothing was published.'
fi
tar -xf "$stage/payload.tar" -C "$stage/files" || {
    rm -rf "$stage"; fail 'The notebook did not arrive intact. Nothing was published.'; }
rm -f "$stage/payload.tar"
# The sender appends this member last, so its presence proves the stream was not cut short.
[ -f "$stage/files/$identity.sendcomplete" ] && rm -f "$stage/files/$identity.sendcomplete" || {
    rm -rf "$stage"; fail 'The notebook did not arrive intact. Nothing was published.'; }
extra=$(ls -A "$stage/files" | grep -v -e "^$identity\$" -e "^$identity\.[a-z]*\$")
if [ -n "$extra" ] || [ ! -f "$stage/files/$identity.metadata" ] || [ ! -f "$stage/files/$identity.content" ]; then
    rm -rf "$stage"; fail 'The notebook archive had unexpected members. Nothing was published.'
fi
{
    printf "identity='%s'\nparent='%s'\n" "$identity" "$parent"
    cat <<'GUARD'
` + tabletSendGuard + `GUARD
    cat <<'APPLY'
cd /home/root/.local/share/remarkable/xochitl || exit 1
stage=".logistics-send-$identity"
outcome=failed
finish() {
    if [ "$outcome" != published ]; then
        for item in "$identity" "$identity".*; do
            if [ -e "$stage/moved" ] && grep -qxF "$item" "$stage/moved"; then rm -rf "./$item"; fi
        done
    fi
    sync
    systemctl start xochitl
    printf '%s\n' "$outcome" > "$stage/outcome"
}
trap finish EXIT
[ -f "$stage/files/$identity.metadata" ] || exit 1
systemctl stop xochitl || exit 1
absent && folder || exit 1
: > "$stage/moved"
for item in "$stage/files"/*; do
    name=${item##*/}
    printf '%s\n' "$name" >> "$stage/moved"
    mv "$item" "./$name" || exit 1
done
sync
outcome=published
APPLY
} > "$stage/apply.sh"
systemd-run --quiet --wait --collect --unit="$unit" /bin/sh "$PWD/$stage/apply.sh" >/dev/null 2>&1
result=$(cat "$stage/outcome" 2>/dev/null)
if [ "$result" = published ]; then rm -rf "$stage"; echo published; exit 0; fi
rm -rf "$stage"
fail 'The tablet could not publish the notebook. Nothing was kept; you can send again.'`
}

// Settle a send by its original ID without resubmitting it.
func tabletStatusCommand(identity string) string {
	return "identity='" + identity + `'
stage=".logistics-send-$identity"
if systemctl is-active --quiet "logistics-send-$identity"; then echo busy; exit 0; fi
if [ -f "$identity.metadata" ]; then rm -rf "$stage"; echo present; exit 0; fi
# No running job and no notebook: the job either failed and rolled back or
# never started. Only the original session starts a job, so it cannot appear.
rm -rf "$stage"
echo absent`
}
