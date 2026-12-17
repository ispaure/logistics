'use strict';
// Markdown cards (text cards and notes) edit in the app's live Markdown view.
// The shared grammar (services/web_assets/live_markdown.js, inlined before the
// canvas scripts) styles headings, emphasis and code as they are typed, and
// the markup of the line or span the caret is in stays visible: '## ' before
// a heading, '**' around bold, '`' around code, a fence around a code block,
// '-' instead of a bullet. The source stays plain text, one block per line, so
// nothing is converted and saving writes exactly what was typed.
const bulletPattern = /^(\s*)([-*+])(?=\s)/;  // the bullets a card draws as '•'
const fencePattern = new RegExp(livePatterns.fence);
const yamlEnd = text => ['---', '...'].includes(text.trim());

function createMarkdownInput(value, label) {
    const root = document.createElement('div');
    root.className = 'live-input';
    root.contentEditable = 'true';
    root.spellcheck = true;
    root.setAttribute('role', 'textbox');
    root.setAttribute('aria-multiline', 'true');
    root.setAttribute('aria-label', label);
    const initial = value.replace(/\r\n?/g, '\n');
    let source = initial, composing = false, dragged = null;
    const lines = [], lineIndex = new WeakMap();
    let shownMarkers = new Set();
    const mutations = new MutationObserver(() => {});
    mutations.observe(root, {childList: true, characterData: true, subtree: true});
    // Decorations replace text nodes, which the browser's own undo cannot
    // follow, so the editor keeps the source history itself. Typing within a
    // moment of the last keystroke joins its undo step, as text boxes do.
    const undo = [{source, first: source.length, last: source.length}], redo = [];
    const TYPING_STEP = 1000;  // ms

    function span(text, classes = []) {
        const element = document.createElement('span');
        element.textContent = text;
        if (classes.length)
            element.classList.add(...classes);
        return element;
    }
    function cut(parts, offsets) {
        return parts.flatMap(part => {
            const edges = [part.start, ...offsets.filter(at => part.start < at && at < part.end), part.end];
            return edges.slice(1).map((end, i) => ({...part, start: edges[i], end,
                text: part.text.slice(edges[i] - part.start, end - part.start)}));
        });
    }
    function renderLine(record) {
        const {element, text, fence} = record;
        element.replaceChildren();
        record.markers = [];
        if (record.yaml) {
            if (text)
                element.append(document.createTextNode(text));
        } else if (fence) {
            if (record.index === fence.first || record.index === fence.last && fence.closed) {
                const marker = span(text, ['live-marker', 'live-fence']);
                fence.markers.push(marker);
                element.append(marker);
            } else if (text)
                element.append(span(text));
        } else {
            const heading = headingPattern.exec(text), bullet = !heading && bulletPattern.exec(text);
            if (heading)
                element.dataset.heading = heading[1].length;
            else
                delete element.dataset.heading;
            let parts = liveSegments(text, heading);
            if (bullet)
                parts = cut(parts, [bullet[1].length, bullet[0].length]);
            for (const part of parts) {
                const marker = span(part.text, part.classes);
                if (bullet && part.start === bullet[1].length && part.end === bullet[0].length) {
                    marker.classList.add('live-bullet');
                    record.markers.push({element: marker, start: 0, end: text.length});
                } else if (part.marker)
                    record.markers.push({element: marker, start: part.marker.start, end: part.marker.end});
                element.append(marker);
            }
        }
        if (!text)
            element.append(document.createElement('br'));
    }
    function render() {
        const fragment = document.createDocumentFragment();
        lines.length = 0;
        shownMarkers.clear();
        const sourceLines = source.split('\n');
        let start = 0, fence = null, yaml = sourceLines[0].trim() === '---';
        for (const text of sourceLines) {
            const element = document.createElement('div'), index = lines.length;
            const opening = !yaml && !fence && fencePattern.exec(text);
            if (opening)
                fence = {marker: opening[1], first: index, last: index, closed: false, markers: []};
            if (fence) {
                fence.last = index;
                fence.closed = !opening && fenceClose(text, fence.marker);
            }
            const record = {element, text, start, index, fence, yaml};
            element.className = yaml ? 'ln live-yaml' : fence ? 'ln live-pre' : 'ln';
            renderLine(record);
            lineIndex.set(element, record);
            lines.push(record);
            fragment.append(element);
            start += text.length + 1;
            if (fence?.closed)
                fence = null;
            if (yaml && index > 0 && yamlEnd(text))
                yaml = false;
        }
        root.replaceChildren(fragment);
        mutations.takeRecords();
    }
    function lineFor(node) {
        while (node && node.parentNode !== root)
            node = node === root ? null : node.parentNode;
        return lineIndex.get(node);
    }
    function lineAt(offset) {
        let first = 0, last = lines.length;
        while (first + 1 < last) {
            const mid = Math.floor((first + last) / 2);
            if (lines[mid].start <= offset)
                first = mid;
            else
                last = mid;
        }
        return lines[first];
    }

    // Lines are the editor's top-level blocks. Right after the browser edits
    // them a line may briefly be loose text or a <br>, so group those too.
    function lineUnits() {
        const units = [];
        let loose = null;
        for (const node of root.childNodes) {
            if (node.nodeName === 'DIV' || node.nodeName === 'P') {
                loose = null;
                units.push([node]);
            } else if (node.nodeName === 'BR') {
                (loose || units[units.push([]) - 1]).push(node);
                loose = null;
            } else {
                if (!loose)
                    units.push(loose = []);
                loose.push(node);
            }
        }
        return units;
    }
    function read() {
        return lineUnits().map(unit => unit.map(node => node.textContent).join('')).join('\n');
    }
    function offsetOf(node, at, readDOM = false) {
        if (!readDOM) {
            const line = lineFor(node);
            if (line) {
                const range = document.createRange();
                range.setStart(line.element, 0);
                range.setEnd(node, at);
                return line.start + range.toString().length;
            }
        }
        let total = 0;
        for (const unit of lineUnits()) {
            const whole = document.createRange();
            whole.setStartBefore(unit[0]);
            whole.setEndAfter(unit[unit.length - 1]);
            if (whole.isPointInRange(node, at)) {
                whole.setEnd(node, at);
                return total + whole.toString().length;
            }
            total += whole.toString().length + 1;
        }
        return Math.max(0, total - 1);
    }
    function selection(readDOM = false) {
        const chosen = getSelection();
        if (!chosen.rangeCount || !root.contains(chosen.getRangeAt(0).startContainer))
            return null;
        const range = chosen.getRangeAt(0);
        return [offsetOf(range.startContainer, range.startOffset, readDOM), offsetOf(range.endContainer, range.endOffset, readDOM)];
    }
    function point(offset) {
        const line = lineAt(offset);
        let remaining = offset - line.start;
        const walker = document.createTreeWalker(line.element, NodeFilter.SHOW_TEXT);
        while (walker.nextNode()) {
            if (remaining <= walker.currentNode.length)
                return [walker.currentNode, remaining];
            remaining -= walker.currentNode.length;
        }
        return [line.element, line.element.childNodes.length];
    }
    function select(first, last = first, show = false) {
        const range = document.createRange();
        range.setStart(...point(first));
        range.setEnd(...point(last));
        getSelection().removeAllRanges();
        getSelection().addRange(range);
        if (show)
            reveal(last);
        refresh();
    }
    // Scrolls the line holding a source offset into view. Layout offsets are
    // not scaled with the board, so this works on zoomed cards too.
    function reveal(offset) {
        const [node] = point(offset);
        const line = node === root ? root.lastElementChild : (node.nodeType === Node.TEXT_NODE ? node.parentNode : node).closest('.ln');
        if (!line)
            return;
        const top = line.offsetTop - root.offsetTop, bottom = top + line.offsetHeight;
        if (top < root.scrollTop || bottom - top > root.clientHeight)
            root.scrollTop = top;
        else if (bottom > root.scrollTop + root.clientHeight)
            root.scrollTop = bottom - root.clientHeight;
    }
    // Moving the caret only changes which markers show; the text stays put.
    function refresh() {
        if (!root.isConnected)
            return document.removeEventListener('selectionchange', refresh);
        if (composing)
            return;
        const chosen = document.activeElement === root ? selection() : null;
        const next = new Set();
        if (chosen) {
            const [first, last] = chosen;
            const firstLine = lineAt(first).index, lastLine = lineAt(last).index;
            for (let i = firstLine; i <= lastLine; i++) {
                const {start, fence, markers} = lines[i];
                if (fence) {
                    const end = lines[fence.last];
                    if (syntaxActive(lines[fence.first].start, end.start + end.text.length, first, last))
                        fence.markers.forEach(marker => next.add(marker));
                    i = fence.last;
                } else {
                    for (const marker of markers)
                        if (syntaxActive(start + marker.start, start + marker.end, first, last))
                            next.add(marker.element);
                }
            }
        }
        for (const marker of shownMarkers)
            if (!next.has(marker)) marker.classList.remove('on');
        for (const marker of next)
            if (!shownMarkers.has(marker)) marker.classList.add('on');
        shownMarkers = next;
    }
    function remember(first, last, typing = false) {
        const top = undo[undo.length - 1], time = Date.now();
        if (top.source === source)
            return;
        redo.length = 0;
        if (typing && top.typing && undo.length > 1 && time - top.time < TYPING_STEP)
            return Object.assign(top, {source, first, last, time});
        undo.push({source, first, last, typing, time});
        if (undo.length > 200)
            undo.shift();
    }
    function replace(first, last, text, chosen = [first + text.length, first + text.length]) {
        source = source.slice(0, first) + text + source.slice(last);
        render();
        select(...chosen, true);
        remember(...chosen);
    }
    function wrap(marker) {
        const chosen = selection();
        if (!chosen)
            return;
        const [first, last] = chosen;
        replace(first, last, marker + source.slice(first, last) + marker, [first + marker.length, last + marker.length]);
    }
    function history(forward) {
        const from = forward ? redo : undo, to = forward ? undo : redo;
        if (forward ? !redo.length : undo.length < 2)
            return;
        const state = from.pop();
        to.push(state);
        const current = forward ? state : undo[undo.length - 1];
        current.time = 0;  // typing after an undo or redo starts a new step
        source = current.source;
        render();
        select(current.first, current.last, true);
    }
    function updateTypedLine() {
        const changes = mutations.takeRecords();
        const line = lineFor(changes[0]?.target);
        // Browser input can also merge, insert or replace whole blocks. Keep
        // the full DOM read for structural edits and changes to Markdown fences.
        if (!line || changes.some(change => lineFor(change.target) !== line) ||
            line.element.querySelector('div,p'))
            return null;
        const text = line.element.textContent, {fence, index, start} = line;
        const changesYaml = index === 0 ? line.yaml !== (text.trim() === '---') :
            line.yaml && yamlEnd(line.text) !== yamlEnd(text);
        const changesFence = !line.yaml && (fence ? index === fence.first || index === fence.last && fence.closed ||
            fenceClose(text, fence.marker) : fencePattern.test(text));
        if (changesYaml || changesFence || text.includes('\n'))
            return null;
        const oldLength = line.text.length;
        source = source.slice(0, start) + text + source.slice(start + oldLength);
        line.text = text;
        const delta = text.length - oldLength;
        for (let i = index + 1; delta && i < lines.length; i++)
            lines[i].start += delta;
        return line;
    }
    function typed() {
        const line = updateTypedLine();
        const chosen = selection(!line);
        if (line) {
            renderLine(line);
            mutations.takeRecords();
        } else {
            source = read();
            render();
        }
        if (chosen)
            select(...chosen);
        remember(...(chosen || [source.length, source.length]), true);
    }
    // The window's Edit menu (desktop) and Note actions (mobile) reach the
    // editor through board.command() while it has focus.
    function command(name) {
        if (name === 'undo' || name === 'redo')
            history(name === 'redo');
        else if (name === 'selectAll')
            select(0, source.length);
        else if (name === 'delete')
            document.execCommand('delete');
    }

    root.addEventListener('beforeinput', ev => {
        if (ev.inputType === 'historyUndo' || ev.inputType === 'historyRedo') {
            ev.preventDefault();
            history(ev.inputType === 'historyRedo');
        } else if (ev.inputType === 'insertParagraph' || ev.inputType === 'insertLineBreak') {
            // A new line is a new block of plain source, never a browser <div>.
            const chosen = selection();
            if (chosen) {
                ev.preventDefault();
                replace(chosen[0], chosen[1], '\n');
            }
        } else if (ev.inputType === 'insertText' && !ev.isComposing && livePatterns.selection.includes(ev.data)) {
            // Typing '*', '_' or '`' over a selection wraps it, as in the main editor.
            const chosen = selection();
            if (chosen && chosen[0] !== chosen[1]) {
                ev.preventDefault();
                wrap(ev.data);
            }
        }
    });
    root.addEventListener('input', ev => {
        if (!composing && !ev.isComposing)
            typed();
    });
    root.addEventListener('compositionstart', () => composing = true);
    root.addEventListener('compositionend', () => {
        composing = false;
        typed();
    });
    root.addEventListener('keydown', ev => {
        const action = ['undo', 'redo', 'bold', 'italic'].find(name => editorKey(name, ev));
        if (!action)
            return;
        ev.preventDefault();
        if (action === 'undo' || action === 'redo')
            history(action === 'redo');
        else
            wrap(action === 'bold' ? '**' : '*');
    });
    // The clipboard carries the Markdown source, never the styled text.
    function copy(ev, remove) {
        const chosen = selection();
        if (!chosen || chosen[0] === chosen[1])
            return;
        ev.preventDefault();
        ev.clipboardData.setData('text/plain', source.slice(...chosen));
        if (remove)
            replace(chosen[0], chosen[1], '');
    }
    root.addEventListener('copy', ev => copy(ev, false));
    root.addEventListener('cut', ev => copy(ev, true));
    root.addEventListener('paste', ev => {
        const chosen = selection();
        ev.preventDefault();
        if (chosen)
            replace(chosen[0], chosen[1], (ev.clipboardData?.getData('text/plain') || '').replace(/\r\n?/g, '\n'));
    });
    // Dragged text drops as plain source; text dragged within the editor moves.
    root.addEventListener('dragstart', () => dragged = selection());
    root.addEventListener('dragend', () => dragged = null);
    root.addEventListener('drop', ev => {
        ev.preventDefault();
        const text = (ev.dataTransfer?.getData('text/plain') || '').replace(/\r\n?/g, '\n');
        const caret = document.caretRangeFromPoint?.(ev.clientX, ev.clientY);
        const at = caret && root.contains(caret.startContainer) ? offsetOf(caret.startContainer, caret.startOffset) : null;
        const moved = dragged;
        dragged = null;
        if (!text || at === null)
            return;
        if (moved && moved[0] !== moved[1] && source.slice(...moved) === text) {
            if (moved[0] <= at && at <= moved[1])
                return;
            source = source.slice(0, moved[0]) + source.slice(moved[1]);
            const to = at > moved[1] ? at - text.length : at;
            return replace(to, to, text, [to, to + text.length]);
        }
        replace(at, at, text, [at, at + text.length]);
    });
    document.addEventListener('selectionchange', refresh);
    root.addEventListener('blur', refresh);

    render();
    return {
        element: root,
        initial,
        get value() { return source; },
        command,
        focusEnd() {
            root.focus({preventScroll: true});
            select(source.length, source.length, true);
        },
    };
}
