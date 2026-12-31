# Shared by the desktop OpenSSH client and the embedded mobile bridge.
# Callers enter the tablet store and supply only validated UUIDs and a fixed action.
set -eu
umask 077
fail() { printf '%s\n' "$1" >&2; exit 3; }
stage="../.logistics-transfer-$batch"
unit="logistics-send-$batch"
owned() { [ -d "$stage" ] && [ ! -L "$stage" ] && [ -f "$stage/owned" ]; }
absent() {
    for entry in "$1" "$1".*; do
        if [ -e "$entry" ] || [ -L "$entry" ]; then return 1; fi
    done
}
folder() {
    [ -z "$parent" ] && return 0
    [ -f "$parent.metadata" ] && [ ! -L "$parent.metadata" ] &&
        grep -q '"type"[[:space:]]*:[[:space:]]*"CollectionType"' "$parent.metadata" &&
        ! grep -q '"deleted"[[:space:]]*:[[:space:]]*true' "$parent.metadata"
}
guard() {
    folder || fail 'The tablet folder changed. Refresh and choose a folder again.'
    for id in $ids; do
        absent "$id" || fail 'A notebook ID is already in use. Refresh and try again.'
    done
    systemctl is-active --quiet xochitl || fail 'The tablet interface is unavailable.'
    # Both Linux process start ticks and /proc/uptime include suspend.
    # systemd's monotonic service timestamp excludes it on sleeping tablets.
    pid=$(systemctl show -p MainPID --value xochitl)
    case "$pid" in ''|0|*[!0-9]*) fail 'The tablet interface is unavailable.' ;; esac
    hz=$(getconf CLK_TCK 2>/dev/null || echo 100)
    ticks=$(awk '{sub(/^.*[)] /, "");print $20}' "/proc/$pid/stat")
    awk -v ticks="$ticks" -v hz="$hz" '{exit !(ticks > 0 && hz > 0 && $1 - ticks / hz >= 180)}' /proc/uptime ||
        fail 'Wait three minutes after the tablet interface restarts, then try again.'
}
case "$action" in
stage)
    if [ "$id" = "$batch" ]; then
        guard
        command -v systemd-run >/dev/null || fail 'This tablet firmware has no systemd-run.'
        mkdir "$stage" || fail 'Could not reserve a tablet staging folder.'
        : > "$stage/owned"
    fi
    owned && [ ! -e "$stage/submitted" ] || fail 'This transfer is no longer open.'
    part="$stage/$id"
    mkdir "$part" || fail 'Could not stage the notebook.'
    trap 'rm -rf "$part" "$stage/input.tar"' EXIT
    cat > "$stage/input.tar" || fail 'Insufficient tablet storage.'
    tar -tf "$stage/input.tar" > "$stage/names" || fail 'The transfer was interrupted.'
    if grep -Eq '^/|(^|/)[.][.](/|$)' "$stage/names" ||
       grep -Evq "^$id(/.*|[.][a-z]+)$" "$stage/names"; then
        fail 'Unexpected notebook members.'
    fi
    tar -xf "$stage/input.tar" -C "$part" || fail 'Could not unpack the notebook.'
    for suffix in content metadata sendcomplete; do
        [ -f "$part/$id.$suffix" ] && [ ! -L "$part/$id.$suffix" ] || fail 'Incomplete notebook.'
    done
    rm "$part/$id.sendcomplete" "$stage/input.tar"
    trap - EXIT
    echo staged
    ;;
status)
    if owned; then
        if [ -f "$stage/submitted" ]; then
            if systemctl is-active --quiet "$unit"; then echo busy; exit 0; fi
            if [ -e "$stage/recovery" ] || [ ! -f "$stage/outcome" ]; then echo uncertain; exit 0; fi
        fi
        rm -rf "$stage"
    fi
    if [ -f "$batch.metadata" ]; then echo present; else echo absent; fi
    ;;
publish)
    owned && [ ! -e "$stage/submitted" ] || fail 'This transfer is not ready.'
    guard
    for id in $ids; do
        [ -f "$stage/$id/$id.metadata" ] && [ -f "$stage/$id/$id.content" ] ||
            fail 'Incomplete notebook selection.'
    done
    # The service continues even if SSH disconnects. Its exit handler runs once
    # for the whole selection, including a failure halfway through publication.
    {
        printf "batch='%s'\nparent='%s'\nids='%s'\npid='%s'\n" "$batch" "$parent" "$ids" "$pid"
        cat <<'APPLY'
set -eu
cd /home/root/.local/share/remarkable/xochitl
stage="../.logistics-transfer-$batch"
lock=../.logistics-publishing
mkdir "$lock" || { echo failed > "$stage/outcome"; exit 1; }
result=failed
stopped=no
finish() {
    trap - EXIT
    set +e
    if [ "$stopped" = yes ]; then
        if [ "$result" != published ]; then
            while read -r id name; do
                if [ ! -e "$stage/$id/$name" ]; then
                    mv "./$name" "$stage/$id/" || touch "$stage/recovery"
                fi
            done < "$stage/moves"
        fi
        sync
        systemctl start xochitl && systemctl is-active --quiet xochitl || touch "$stage/recovery"
    fi
    if [ -e "$stage/recovery" ]; then result=uncertain; fi
    echo "$result" > "$stage/outcome"
    rmdir "$lock"
}
trap finish EXIT
[ "$(systemctl show -p MainPID --value xochitl)" = "$pid" ] || exit 1
: > "$stage/moves"
stopped=yes
systemctl stop xochitl
if [ -n "$parent" ]; then
    [ -f "$parent.metadata" ] && [ ! -L "$parent.metadata" ] || exit 1
    grep -q '"type"[[:space:]]*:[[:space:]]*"CollectionType"' "$parent.metadata"
    if grep -q '"deleted"[[:space:]]*:[[:space:]]*true' "$parent.metadata"; then exit 1; fi
fi
for id in $ids; do
    for entry in "$id" "$id".*; do
        if [ -e "$entry" ] || [ -L "$entry" ]; then exit 1; fi
    done
    for src in "$stage/$id"/*; do
        name=${src##*/}
        echo "$id $name" >> "$stage/moves"
        mv "$src" "./$name"
    done
done
result=published
APPLY
    } > "$stage/apply.sh"
    : > "$stage/submitted"
    systemd-run --quiet --wait --collect --unit="$unit" /bin/sh "$PWD/$stage/apply.sh" >/dev/null 2>&1 || :
    case "$(cat "$stage/outcome" 2>/dev/null)" in
        published) rm -rf "$stage"; echo published ;;
        failed) rm -rf "$stage"; fail 'The transfer stopped. No notebooks were added.' ;;
        *) fail 'Check Send Status before trying again.' ;;
    esac
    ;;
*) fail 'Unsupported tablet transfer.' ;;
esac
