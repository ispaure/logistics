"""Apply skin rules to the displayed DOM without editing its source content."""

import json

from . import high_contrast, paper
from .media import DEFAULT, MEDIA_ROLES, current


_STYLE = 'logistics-media-appearance'
_SELECTORS = {
    'thumbnail': '[data-media-role="thumbnail"]',
    'image': 'img:not([data-media-role]):not([role="presentation"]), svg image, [data-media-role="image"]',
    'video': 'video, [data-media-role="video"]',
}


def stylesheet(preferences=None):
    preferences = preferences or current()
    profile = preferences.profile
    rules = [high_contrast.web_styles(profile)] if profile.high_contrast else []
    for role in MEDIA_ROLES:
        treatment = preferences.for_role(role)
        if treatment != DEFAULT:
            rules.append(f'{_SELECTORS[role]}{{{treatment.css()}}}')
    if profile.simulate:
        rules.append('''
            #logistics-paper-texture {
                position:fixed;inset:0;z-index:2147483646;pointer-events:none;
                background-image:radial-gradient(#292820 15%, transparent 62%);
                background-size:3px 3px;opacity:.07;
            }
        ''')
    if profile.ghost:
        rules.append('''
            .logistics-ghost :where(p,li,h1,h2,h3,h4,figcaption) {
                text-shadow:1px .7px 0 #1c251332;
            }
            .logistics-ghost :where(img,canvas[data-media-role]) {
                outline:1px solid #1c251322;outline-offset:1px;
            }
        ''')
    return '\n'.join(rules)


def update_script():
    """Reapply the same style without reloading or disturbing page position."""
    preferences = current()
    css = json.dumps(stylesheet(preferences))
    canvas = json.dumps({role: dict(saturation=item.saturation, contrast=item.contrast,
                                    opacity=item.opacity, paper=item.paper)
                         for role in MEDIA_ROLES if (item := preferences.for_role(role)) != DEFAULT})
    svg = json.dumps(paper.web_filter() if preferences.profile.simulate else '')
    refresh = json.dumps(preferences.profile.refresh)
    ghost = json.dumps(preferences.profile.ghost)
    contrast = json.dumps(preferences.profile.high_contrast)
    return (f'(()=>{{const id={json.dumps(_STYLE)},css={css},canvas={canvas},svg={svg},'
            f'refresh={refresh},ghost={ghost},contrast={contrast};'
            + _UPDATE + '})()')


_UPDATE = f'''
    const old=document.getElementById(id);
    if(!css) old?.remove();
    else {{
        const style=old||document.createElement('style');
        style.id=id;
        if(style.textContent!==css) style.textContent=css;
        if(!old) (document.head||document.documentElement).appendChild(style);
    }}
    const root = document.documentElement;
    root.toggleAttribute('data-logistics-contrast', contrast);
    const body = document.body || root;
    let filter = document.getElementById('logistics-paper-filter');
    let texture = document.getElementById('logistics-paper-texture');
    if (!svg) {{filter?.remove();texture?.remove();}}
    else if (!filter) {{
        filter = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        filter.id = 'logistics-paper-filter';
        filter.setAttribute('width', '0');
        filter.setAttribute('height', '0');
        filter.setAttribute('aria-hidden', 'true');
        filter.style.position = 'absolute';
        filter.innerHTML = svg;
        body.appendChild(filter);
        texture = document.createElement('div');
        texture.id = 'logistics-paper-texture';
        texture.setAttribute('aria-hidden','true');
        body.appendChild(texture);
    }}
    if (window.logisticsRefresh) window.logisticsRefresh.dispose();
    if (refresh || ghost) {{
        const reduced = matchMedia('(prefers-reduced-motion: reduce)');
        let timer, ghostTimer, last = -Infinity, overlay, animation;
        const pulse = () => {{
            timer = 0;
            if (reduced.matches || document.hidden || performance.now() - last < {paper.REFRESH_COOLDOWN_MS})
                return;
            last = performance.now();
            if (ghost) {{
                root.classList.add('logistics-ghost');
                clearTimeout(ghostTimer);
                ghostTimer = setTimeout(() => root.classList.remove('logistics-ghost'), 290);
            }}
            if (!refresh) return;
            if (!overlay) {{
                overlay = document.createElement('div');
                overlay.setAttribute('aria-hidden','true');
                overlay.id = 'logistics-paper-refresh';
                overlay.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;'
                    + 'background:{paper.REFRESH_INK};opacity:0';
                body.appendChild(overlay);
            }}
            animation = overlay.animate([{{opacity:.115}},{{opacity:0}}],
                                        {{duration:{paper.REFRESH_DURATION_MS},easing:'ease-out'}});
        }};
        const schedule = () => {{
            clearTimeout(timer);
            timer = setTimeout(pulse, {paper.REFRESH_IDLE_MS});
        }};
        window.addEventListener('scroll', schedule, {{capture:true,passive:true}});
        window.addEventListener('logistics-screen-shift', schedule);
        window.logisticsRefresh = {{dispose() {{
            clearTimeout(timer);clearTimeout(ghostTimer);animation?.cancel();overlay?.remove();
            root.classList.remove('logistics-ghost');
            window.removeEventListener('scroll', schedule, true);
            window.removeEventListener('logistics-screen-shift', schedule);
        }}}};
    }} else {{
        delete window.logisticsRefresh;
    }}
    window.logisticsMedia=canvas;
    window.dispatchEvent(new Event('logistics-media-appearance'));
'''
