'use strict';

function createIdleViewControls(bar) {
    const idleDelay = 3000;
    const fadeDuration = 180;
    let timer;

    function hide() {
        clearTimeout(timer);
        bar.hidden = true;
        bar.classList.remove('ec-view-fading');
    }

    function show() {
        clearTimeout(timer);
        bar.hidden = false;
        bar.classList.remove('ec-view-fading');
        timer = setTimeout(() => {
            if (bar.querySelector(':focus-visible'))
                return;
            bar.classList.add('ec-view-fading');
            timer = setTimeout(hide, fadeDuration);
        }, idleDelay);
    }

    for (const event of ['pointerdown', 'click', 'focusin', 'focusout'])
        bar.addEventListener(event, () => {
            if (!bar.hidden)
                show();
        });
    return {show, hide};
}
