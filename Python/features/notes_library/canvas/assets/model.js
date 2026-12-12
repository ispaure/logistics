'use strict';
class CanvasModel {
    constructor(data, writable) {
        this.writable = writable;
        this.past = [];
        this.future = [];
        this.version = this.sequence = this.saved = 0;
        this.historyCost = 0;
        this.rows = {nodes: data.nodes, edges: data.edges};
        this.reindex();
    }
    reindex() {
        this.nodes = new Map(this.rows.nodes.map(row => [row.id, row]));
        this.edges = new Map(this.rows.edges.map(row => [row.id, row]));
    }
    commit(collections) {
        if (!this.writable)
            return false;
        const edits = [];
        for (const [key, changes] of Object.entries(collections)) {
            const indices = new Map(this.rows[key].map((row, i) => [row.id, i]));
            let append = indices.size;
            for (const [id, next] of changes) {
                const old = this[key].get(id);
                if (old === next || (old && next && JSON.stringify(old) === JSON.stringify(next)))
                    continue;
                edits.push({key, id, old, next, index: indices.get(id) ?? append++});
            }
        }
        if (!edits.length)
            return false;
        const cost = JSON.stringify(edits).length;
        const command = {edits, before: this.version, after: ++this.sequence, cost};
        this.past.push(command);
        this.historyCost += cost;
        while (this.past.length > 1 && (this.past.length > 150 || this.historyCost > 4 * 1024 * 1024)) {
            this.historyCost -= this.past.shift().cost;
        }
        this.future = [];
        this.apply(command, true);
        return true;
    }
    apply(command, forward) {
        for (const key of ['nodes', 'edges']) {
            const updates = new Map();
            const inserts = [];
            for (const edit of command.edits) {
                if (edit.key !== key)
                    continue;
                const value = forward ? edit.next : edit.old;
                if (value && !this[key].has(edit.id))
                    inserts.push([edit.index, value]);
                updates.set(edit.id, value);
            }
            if (!updates.size)
                continue;
            const rows = this.rows[key]
                             .map(row => updates.has(row.id) ? updates.get(row.id) : row)
                             .filter(Boolean);
            inserts.sort((a, b) => a[0] - b[0]).forEach(([index, row]) => rows.splice(index, 0, row));
            this.rows[key] = rows;
        }
        this.reindex();
        this.version = forward ? command.after : command.before;
    }
    history(redo) {
        if (!this.writable)
            return false;
        const src = redo ? this.future : this.past;
        const command = src.pop();
        if (!command)
            return false;
        (redo ? this.past : this.future).push(command);
        this.historyCost += redo ? command.cost : -command.cost;
        this.apply(command, redo);
        return true;
    }
    freshId() {
        let id;
        do {
            const bytes = crypto.getRandomValues(new Uint8Array(8));
            id = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
        } while (this.nodes.has(id) || this.edges.has(id));
        return id;
    }
}
