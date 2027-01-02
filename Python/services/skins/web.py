"""Apply skin rules to the displayed DOM without editing its source content."""

from base64 import b64encode
import json

from . import high_contrast, paper
from .media import DEFAULT, MEDIA_ROLES, current


STYLE_ID = 'logistics-media-appearance'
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
        light_texture, dark_texture = (b64encode(paper.texture_png(dark)).decode('ascii')
                                       for dark in (False, True))
        saturation = preferences.for_role('image').saturation
        rules.append(f'''
            [data-logistics-eink], [data-logistics-eink] body * {{
                animation:none!important;transition:none!important;scroll-behavior:auto!important;
            }}
            #logistics-paper-texture {{
                position:fixed;inset:0;z-index:2147483646;pointer-events:none;
                background-image:url(data:image/png;base64,{light_texture});
                background-size:4px 4px;
            }}
            [data-logistics-eink] #paperWrap {{
                background:#fff;color-scheme:light;
                filter:saturate({saturation}) url(#logistics-notebook-paper-light);
            }}
            [data-logistics-eink] #paperWrap #paper {{
                filter:none;opacity:1;box-shadow:none;
            }}
            [data-logistics-eink] #paperWrap #pdfBackground {{
                filter:none;opacity:1;
            }}
            @media (prefers-color-scheme: dark) {{
                #logistics-paper-texture {{background-image:url(data:image/png;base64,{dark_texture})}}
                [data-logistics-eink] #paperWrap {{
                    background:#000;color-scheme:dark;
                    filter:saturate({saturation}) url(#logistics-notebook-paper-dark);
                }}
                [data-logistics-eink] #paperWrap #pdfBackground {{filter:invert(1)}}
            }}
        ''')
    return '\n'.join(rules)


def update_script():
    """Reapply the same style without reloading or disturbing page position."""
    preferences = current()
    css = json.dumps(stylesheet(preferences))
    canvas = json.dumps({role: dict(saturation=item.saturation, contrast=item.contrast,
                                    opacity=item.opacity, paper=item.paper)
                         for role in MEDIA_ROLES if (item := preferences.for_role(role)) != DEFAULT})
    svg = json.dumps(paper.web_filter() + paper.notebook_tone(preferences.profile)
                     if preferences.profile.simulate else '')
    refresh = json.dumps(preferences.profile.refresh)
    ghost = json.dumps(preferences.profile.ghost)
    contrast = json.dumps(preferences.profile.high_contrast)
    return (f'(()=>{{const id={json.dumps(STYLE_ID)},css={css},canvas={canvas},svg={svg},'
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
    root.toggleAttribute('data-logistics-eink', !!svg);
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
    if (filter && filter.innerHTML !== svg) filter.innerHTML = svg;
    if (window.logisticsRefresh) window.logisticsRefresh.dispose();
    if (refresh || ghost) {{
        const reduced = matchMedia('(prefers-reduced-motion: reduce)');
        let timer, last=-Infinity, outgoing, residue, residueAnimation, sweep, sweepAnimation;
        const isDark = () => matchMedia('(prefers-color-scheme: dark)').matches;
        const available = () => !document.hidden && !reduced.matches;
        const clearResidue = (clearPending = true) => {{
            if (clearPending) outgoing = null;
            residueAnimation?.cancel();
            residue?.remove();
            residue = null;
            root.classList.remove('logistics-ghost');
        }};
        const capture = surface => {{
            if (!ghost || !available() || !(surface instanceof HTMLCanvasElement)
                    || !surface.width || !surface.height) return;
            const r = surface.getBoundingClientRect();
            const x = Math.max(0, r.left), y = Math.max(0, r.top);
            const w = Math.min(innerWidth, r.right) - x, h = Math.min(innerHeight, r.bottom) - y;
            if (w < 2 || h < 2) return;
            const scale = Math.min(1, {paper.IMPRINT_MAX_EDGE}/Math.max(w,h));
            const bitmap = document.createElement('canvas');
            bitmap.width = Math.max(1, Math.round(w*scale));
            bitmap.height = Math.max(1, Math.round(h*scale));
            let context = bitmap.getContext('2d', {{willReadFrequently:true}});
            if (!context) return;
            const read = rect => {{
                context.clearRect(0,0,bitmap.width,bitmap.height);
                const sx = surface.width/rect.width, sy = surface.height/rect.height;
                context.drawImage(surface, (x-rect.left)*sx, (y-rect.top)*sy, w*sx, h*sy,
                                  0,0,bitmap.width,bitmap.height);
                return context.getImageData(0,0,bitmap.width,bitmap.height);
            }};
            try {{outgoing = {{bitmap, context, read, surface, pixels:read(r), x,y,w,h}};}}
            catch (_) {{outgoing = null;}}
        }};
        const leaveInk = () => {{
            const previous = outgoing;
            clearResidue();
            if (!previous || !previous.surface.isConnected || !available()) return;
            const {{bitmap,context,read,surface,pixels,x,y,w,h}} = previous;
            let next;
            try {{next = read(surface.getBoundingClientRect()).data;}} catch (_) {{return;}}
            const old = pixels.data, dark = isDark();
            const strength = (data, i) => {{
                const luminance = .2126*data[i] + .7152*data[i+1] + .0722*data[i+2];
                return (dark ? luminance : 255-luminance)*data[i+3]/255;
            }};
            for(let i=0;i<old.length;i+=4) {{
                const trace = strength(old,i) - strength(next,i);
                old[i+3] = trace > 28 ? Math.min(255, (trace-28)*1.2) : 0;
                old[i] = old[i+1] = old[i+2] = dark ? 246 : 23;
            }}
            context.putImageData(pixels,0,0);
            bitmap.setAttribute('aria-hidden','true');
            bitmap.style.cssText = `position:fixed;pointer-events:none;z-index:2147483645;
                left:${{x}}px;top:${{y}}px;width:${{w}}px;height:${{h}}px;opacity:0`;
            body.appendChild(bitmap);
            residue = bitmap;
            root.classList.add('logistics-ghost');
            residueAnimation = bitmap.animate([{{opacity:{paper.IMPRINT_ALPHA},offset:0}},
                {{opacity:{paper.IMPRINT_ALPHA},offset:.12}}, {{opacity:.10,offset:.46}}, {{opacity:0}}],
                {{duration:{paper.IMPRINT_CLEAR_MS},easing:'ease-out'}});
            residueAnimation.onfinish = () => {{if(residue===bitmap) clearResidue(false);}};
        }};
        const pulse = () => {{
            timer = 0;
            if (!available() || performance.now()-last < {paper.REFRESH_COOLDOWN_MS}) return;
            last = performance.now();
            if (ghost) leaveInk();
            if (!refresh) return;
            if (!sweep) {{
                sweep = document.createElement('div');
                sweep.setAttribute('aria-hidden','true');
                sweep.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;opacity:0';
                body.appendChild(sweep);
            }}
            const ink = isDark() ? 'rgba(238,238,230,.085)' : 'rgba(25,26,23,.085)';
            sweep.style.backgroundImage = `linear-gradient(transparent 45%,${{ink}},transparent 55%)`;
            sweepAnimation?.cancel();
            sweepAnimation = sweep.animate([{{transform:'translateY(-60%)', opacity:1}},
                  {{transform:'translateY(60%)', opacity:0}}],
                  {{duration:{paper.REFRESH_DURATION_MS}, easing:'ease-out'}});
        }};
        const schedule = () => {{clearTimeout(timer);timer=setTimeout(pulse,{paper.REFRESH_IDLE_MS});}};
        const conceal = () => {{if(document.hidden) {{clearTimeout(timer);clearResidue();sweepAnimation?.cancel();}}}};
        window.addEventListener('scroll',schedule,{{capture:true,passive:true}});
        window.addEventListener('logistics-screen-shift',schedule);
        document.addEventListener('visibilitychange',conceal);
        window.logisticsRefresh = {{imprint:capture, dispose() {{
            clearTimeout(timer);clearResidue();sweepAnimation?.cancel();sweep?.remove();
            window.removeEventListener('scroll',schedule,true);
            window.removeEventListener('logistics-screen-shift',schedule);
            document.removeEventListener('visibilitychange',conceal);
        }}}};
    }} else {{
        delete window.logisticsRefresh;
    }}
    window.logisticsMedia=canvas;
    window.dispatchEvent(new Event('logistics-media-appearance'));
'''
