'use strict';

// Fold related actions into their own menus in priority order. Keep each
// group's primary action visible as long as the measured row has room.
function fitActionGroups(groups, available, gap, {groupAll = false} = {}) {
    const overflowed = 'ec-action-overflowed';
    for (const {items, trigger} of groups) {
        trigger.hidden = true;
        for (const button of items) button.classList.remove(overflowed);
    }
    if (!groupAll && available === Infinity) return;
    function fits() {
        const shown = groups.flatMap(({items, trigger}) => [...items, trigger])
            .filter(button => !button.hidden && !button.classList.contains(overflowed));
        return shown.reduce((width, button) => width + button.offsetWidth, 0) +
            gap * Math.max(0, shown.length - 1) <= available;
    }
    for (const keepPrimary of groupAll ? [false] : [true, false]) {
        for (const {items, trigger, primary} of groups) {
            if (!groupAll && fits()) return;
            const fold = items.filter(button => !button.hidden && !button.classList.contains(overflowed) &&
                (!keepPrimary || button !== primary));
            if (fold.length <= (trigger.hidden ? 1 : 0)) continue;
            trigger.hidden = false;
            for (const button of fold) button.classList.add(overflowed);
        }
    }
}
