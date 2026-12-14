// Live Markdown display parts, shared by the web editors that style Markdown
// as it is typed. ``livePatterns`` and ``liveSpans`` come first, from the
// toolkit-free grammar (commonUtils.formats.markdown.editing); each page keeps
// its own DOM, caret mapping, source and undo.
const inlinePatterns = livePatterns.inline.map(pattern => new RegExp(pattern, 'gu'));
const headingPattern = new RegExp(livePatterns.heading);

// Splits one line of source into display parts. Each part carries the classes
// that style it (live-bold, live-italic, live-code, live-marker) and, for
// syntax markers, the line interval of the construct that owns them, so the
// page can show the markers while the caret or selection touches it.
// ``heading`` is a match of headingPattern, or null where headings do not apply.
function liveSegments(text, heading = headingPattern.exec(text), spans = liveSpans(text)) {
    const boundaries = new Set([0, text.length]);
    if (heading) boundaries.add(heading[0].length);
    for (const span of spans) for (const offset of [span.start, span.start + span.marker.length,
            span.end - span.marker.length, span.end]) boundaries.add(offset);
    const offsets = [...boundaries].sort((a, b) => a - b), parts = [];
    for (let part = 0; part < offsets.length - 1; part++) {
        const start = offsets[part], end = offsets[part + 1], classes = [];
        const active = spans.filter(span => span.start <= start && start < span.end);
        const inHeading = Boolean(heading && start < heading[0].length);
        const owners = active.filter(span => start < span.start + span.marker.length || start >= span.end - span.marker.length);
        for (const span of active) {
            if (owners.includes(span)) continue;
            if (span.marker.startsWith('`')) classes.push('live-code');
            else {
                if (span.marker.length >= 2) classes.push('live-bold');
                if ([1, 3].includes(span.marker.length)) classes.push('live-italic');
            }
        }
        let marker = null;
        if (inHeading) marker = {heading: true, start: 0, end: text.length};
        else if (owners.length) marker = {heading: false, start: Math.min(...owners.map(span => span.start)),
            end: Math.max(...owners.map(span => span.end))};
        if (marker) classes.push('live-marker');
        parts.push({start, end, text: text.slice(start, end), classes, marker});
    }
    return parts;
}

// A line that closes a fence opened by ``marker`` (livePatterns.fence group 1),
// as commonUtils' fence_close() decides it.
function fenceClose(text, marker) {
    return new RegExp('^ {0,3}' + (marker[0] === '~' ? '~' : '`') + '{' + marker.length + ',}\\s*$').test(text);
}
