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
    function interval(element, start, end) {
        element.dataset.start = start;
        element.dataset.end = end;
    }
    function cut(parts, offsets) {
        return parts.flatMap(part => {
            const edges = [part.start, ...offsets.filter(at => part.start < at && at < part.end), part.end];
            return edges.slice(1).map((end, i) => ({...part, start: edges[i], end,
                text: part.text.slice(edges[i] - part.start, end - part.start)}));
        });
    }
    function render() {
        const lines = document.createDocumentFragment();
        let offset = 0, fence = null;
        for (const text of source.split('\n')) {
            const line = document.createElement('div'), start = offset;
            line.className = 'ln';
            offset += text.length + 1;
            const opening = !fence && fencePattern.exec(text);
            if (fence || opening) {
                // Code blocks are monospace and never parsed; their fences
                // show while the caret is anywhere in the block.
                line.classList.add('live-pre');
                if (opening)
                    fence = {marker: opening[1], start, spans: []};
                const closing = !opening && fenceClose(text, fence.marker);
                if (opening || closing) {
                    const marker = span(text, ['live-marker', 'live-fence']);
                    fence.spans.push(marker);
                    line.append(marker);
                } else if (text)
                    line.append(span(text));
                if (closing) {
                    fence.spans.forEach(marker => interval(marker, fence.start, start + text.length));
                    fence = null;
                }
            } else {
                const heading = headingPattern.exec(text), bullet = !heading && bulletPattern.exec(text);
                if (heading)
                    line.dataset.heading = heading[1].length;
                let parts = liveSegments(text, heading);
                if (bullet)
                    parts = cut(parts, [bullet[1].length, bullet[0].length]);
                for (const part of parts) {
                    const element = span(part.text, part.classes);
                    if (bullet && part.start === bullet[1].length && part.end === bullet[0].length) {
                        element.classList.add('live-bullet');
                        interval(element, start, start + text.length);
                    } else if (part.marker)
                        interval(element, start + part.marker.start, start + part.marker.end);
                    line.append(element);
                }
            }
            if (!text)
                line.append(document.createElement('br'));
            lines.append(line);
        }
        if (fence)
            fence.spans.forEach(marker => interval(marker, fence.start, source.length));
        root.replaceChildren(lines);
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
    function offsetOf(node, at) {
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
    function selection() {
        const chosen = getSelection();
        if (!chosen.rangeCount || !root.contains(chosen.getRangeAt(0).startContainer))
            return null;
        const range = chosen.getRangeAt(0);
        return [offsetOf(range.startContainer, range.startOffset), offsetOf(range.endContainer, range.endOffset)];
    }
    function point(offset) {
        for (const line of root.children) {
            const length = line.textContent.length;
            if (offset <= length) {
                const walker = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
                while (walker.nextNode()) {
                    if (offset <= walker.currentNode.length)
                        return [walker.currentNode, offset];
                    offset -= walker.currentNode.length;
                }
                return [line, 0];
            }
            offset -= length + 1;
        }
        return [root, root.childNodes.length];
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
        const chosen = document.activeElement === root ? selection() : null;
        for (const element of root.querySelectorAll('[data-start]'))
            element.classList.toggle('on', !!chosen &&
                syntaxActive(+element.dataset.start, +element.dataset.end, chosen[0], chosen[1]));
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
    function typed() {
        const chosen = selection();
        source = read();
        render();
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
        if (!(ev.ctrlKey || ev.metaKey) || ev.altKey)
            return;
        const key = ev.key.toLowerCase();
        if (key === 'z' || key === 'y') {
            ev.preventDefault();
            history(key === 'y' || ev.shiftKey);
        } else if ((key === 'b' || key === 'i') && !ev.shiftKey) {
            ev.preventDefault();
            wrap(key === 'b' ? '**' : '*');
        }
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
