'use strict';
// Videos play in place: a native <video> element floats over its card and
// follows the camera. The host returns a loopback stream URL for the file.
const VIDEO_SUFFIXES = /\.(mp4|m4v|mov|webm|mkv|avi|mpe?g|ts|m2ts|wmv|ogv)$/i;
const players = new Map();  // card id -> {box, video}

function isVideo(n) {
    return n?.type === 'file' && VIDEO_SUFFIXES.test(n.file || '');
}
function playVideo(n) {
    if (players.has(n.id))
        return players.get(n.id).video.play();
    board.tell('Opening video…');
    board.send({op: 'video', name: n.file, embedded: isEmbedded(n), key: n.id});
}
board.playVideo = (id, url) => {
    const n = board.model?.nodes.get(id);
    if (!n || players.has(id))
        return;
    board.tell('');
    const box = document.createElement('div');
    box.className = 'player';
    const video = document.createElement('video');
    Object.assign(video, {controls: true, autoplay: true, playsInline: true, src: url});
    video.setAttribute('aria-label', 'Video: ' + fileTitle(n));
    const close = document.createElement('button');
    close.type = 'button';
    close.textContent = '×';
    close.setAttribute('aria-label', 'Close video');
    close.onclick = () => stopVideo(id);
    video.onerror = () => {
        stopVideo(id);
        board.tell('This video format cannot play here. Use Open to play it in the video player.');
    };
    // A ring turns over the black box until the video can play.
    const spinner = document.createElement('span');
    spinner.className = 'spinner';
    video.addEventListener('loadeddata', () => spinner.remove(), {once: true});
    box.append(video, spinner, close);
    document.getElementById('stage').append(box);
    players.set(id, {box, video});
    placePlayers();
};
function stopVideo(id) {
    const player = players.get(id);
    if (!player)
        return;
    player.video.pause();
    player.video.removeAttribute('src');
    player.video.load();
    player.box.remove();
    players.delete(id);
}
// Called after each paint: keep every player over its card, or drop it if the card is gone.
function placePlayers() {
    const {x, y, z} = board.camera, header = 32;
    for (const [id, {box}] of players) {
        const n = board.model?.nodes.get(id);
        if (!n) {
            stopVideo(id);
            continue;
        }
        const g = board.geometry(n);
        Object.assign(box.style, {
            left: x + g.x * z + 'px', top: y + (g.y + header) * z + 'px',
            width: g.width * z + 'px', height: Math.max(1, g.height - header) * z + 'px'
        });
    }
}
