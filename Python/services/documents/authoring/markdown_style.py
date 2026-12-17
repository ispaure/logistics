"""Responsive writing surface; formatting overlays never resize the document."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

READING_CSS = '''
html{-webkit-text-size-adjust:100%;text-size-adjust:100%}
html body{max-width:800px;margin:0 auto;padding:20px 24px calc(32px + var(--document-bottom-inset,0px));box-sizing:border-box;line-height:1.65}
html body h1{font-size:2em}html body h2{font-size:1.55em}html body h3{font-size:1.25em}
html body h4{font-size:1.1em}html body h5,html body h6{font-size:1em}
html body h1,html body h2,html body h3,html body h4,html body h5,html body h6{letter-spacing:-.02em;font-weight:700;line-height:1.25;margin:.6em 0 .4em}
html body p{margin:.35em 0 .85em}
html body ul,html body ol{margin:.4em 0 .9em;padding-left:1.5em}
html body li>ul,html body li>ol{margin-bottom:.2em}
html body code{font-family:ui-monospace,monospace;font-size:.88em}
html body pre{font-size:1em}
html body table{font-size:1em}
html body pre{border:0;border-radius:12px;background:var(--surface,ButtonFace)}
html body blockquote{border-left-color:var(--accent,GrayText)}
@media(max-width:380px){html body{padding:16px 16px calc(16px + var(--document-bottom-inset,0px))}}
'''

EDITOR_CSS = r'''
:root { color-scheme: light dark; --toolbar-height: 56px; }
* { box-sizing: border-box; }
html, body { height: 100%; margin: 0; overflow: hidden; -webkit-text-size-adjust: 100%; text-size-adjust: 100%; }
body {
    display: flex; flex-direction: column; min-height: 0;
    font-family: -apple-system,BlinkMacSystemFont,sans-serif; line-height: 1.65;
    background: var(--window, Canvas); color: var(--text, CanvasText);
    -webkit-text-size-adjust: 100%;
}
button, select, input, summary { font: inherit; color: inherit; min-height: 44px; }
button, summary {
    border: 0; border-radius: 10px; background: transparent; cursor: pointer;
    touch-action: manipulation;
}
button:active, summary:active, button[aria-pressed=true] {
    background: var(--hover, ButtonFace); color: var(--accent, Highlight);
}
button:focus-visible, summary:focus-visible, select:focus-visible {
    outline: 2px solid var(--accent, Highlight); outline-offset: -2px;
}
button[disabled] { opacity: .45; cursor: default; }
nav, dialog { font-size: 1rem; line-height: 1.4; }
nav {
    flex: 0 0 var(--toolbar-height); display: flex; align-items: center; gap: 2px;
    padding: 4px 8px; z-index: 2;
}
.mode-label { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: .8em; font-weight: 600; padding: 0 8px; }
.icon-button { width: 44px; padding: 0; display: inline-flex; align-items: center; justify-content: center; }
.icon-button svg, summary svg { width: 20px; height: 20px; pointer-events: none; }
nav details { margin-left: auto; }
summary { display: flex; align-items: center; justify-content: center; gap: 6px; padding: 0 10px; list-style: none; font-size: .85em; font-weight: 600; }
summary::-webkit-details-marker { display: none; }
details[open] summary { background: var(--surface, ButtonFace); }
.format-menu {
    position: fixed; top: var(--toolbar-height); right: 8px; left: 8px;
    max-width: 480px; margin-left: auto; max-height: calc(100% - var(--toolbar-height) - 8px);
    overflow: auto; overscroll-behavior: contain; display: flex; flex-wrap: wrap;
    align-content: flex-start; align-items: center; gap: 6px; padding: 12px;
    border: 1px solid var(--border, GrayText); border-radius: 16px;
    background: var(--surface, Canvas); box-shadow: 0 8px 28px #0003;
}
.format-menu label { display: flex; align-items: center; gap: 8px; width: 100%; font-size: .85em; }
.format-menu select { flex: 1; min-width: 0; border-radius: 8px; padding: 0 8px; background: var(--window, Canvas); }
.format-menu .icon-button { background: var(--window, Canvas); }
.compact-formatting { display: none; }
#notice { flex-shrink: 0; margin: 0; padding: 6px 12px; font-size: .85em; background: var(--surface, Canvas); }
#notice:empty { display: none; }
#document {
    flex: 1; min-height: 0; width: 100%; max-width: 800px; margin: 0 auto;
    overflow: auto; overflow-wrap: anywhere; overscroll-behavior: contain;
    scroll-padding: 12px 0; padding: 20px 24px calc(32px + var(--document-bottom-inset, 0px));
    display: flex; flex-direction: column; -webkit-overflow-scrolling: touch;
}
section { flex-shrink: 0; outline: none; min-height: 1em; }
section[contenteditable=true]:last-child { flex: 1; min-height: 6em; }
section:empty { display: none; }
#document h1, #document h2, #document h3, #document h4, #document h5, #document h6 {
    line-height: 1.25; letter-spacing: -.02em; margin: .6em 0 .4em; font-weight: 700;
}
#document h1 { font-size: 2em; } #document h2 { font-size: 1.55em; }
#document h3 { font-size: 1.25em; } #document h4 { font-size: 1.1em; }
#document h5, #document h6 { font-size: 1em; }
#document p { margin: .35em 0 .85em; }
#document p, #document li { text-align: var(--logistics-text-align, start); }
#document ul, #document ol { margin: .4em 0 .9em; padding-left: 1.5em; }
#document li > ul, #document li > ol { margin-bottom: .2em; }
#document a { color: var(--accent, LinkText); text-underline-offset: .15em; }
#document blockquote { margin: .5em 0 1em; border-left: 3px solid var(--accent, GrayText); padding: .1em 1em; }
#document pre:not(.md-prop-yaml) { font-size: 1em; white-space: pre; overflow-x: auto; padding: 12px; border-radius: 12px; background: var(--surface, ButtonFace); }
#document code { font-family: ui-monospace, monospace; font-size: .88em; }
#document :not(pre) > code { padding: .12em .3em; border-radius: 4px; background: var(--surface, ButtonFace); }
#document .live-bold { font-weight: 700; }
#document .live-italic { font-style: italic; }
#document .live-code { font-family: ui-monospace, monospace; font-size: .88em; background: var(--surface, ButtonFace); }
#document .live-marker { color: GrayText; font-weight: normal; font-style: normal; }
#document .live-marker { font-size: 0; }
#document [data-live-heading] { font-weight: 700; line-height: 1.25; }
#document [data-live-heading="1"] { font-size: 2em; }
#document [data-live-heading="2"] { font-size: 1.55em; }
#document [data-live-heading="3"] { font-size: 1.25em; }
#document [data-live-heading="4"] { font-size: 1.1em; }
#document img { max-width: 100%; height: auto; border-radius: 8px; }
#document table { border-collapse: collapse; max-width: 100%; display: block; overflow-x: auto; margin: .5em 0 1em; }
#document td, #document th { border: 1px solid var(--border, GrayText); padding: 8px 12px; min-width: 5em; }
#document th { background: var(--surface, ButtonFace); text-align: start; }
section[data-source-only] { border-left: 2px solid var(--border, GrayText); padding-left: 12px; }
section[data-source-only]::after { content: 'Edit this block in Source'; display: block; color: var(--text, CanvasText); font-size: .75em; margin-bottom: .8em; }
p[data-editor-boundary] { margin: 0 !important; min-height: .5em; line-height: .5em; }
dialog {
    color: var(--text, CanvasText); background: var(--window, Canvas);
    border: 1px solid var(--border, GrayText); border-radius: 18px; padding: 20px;
    width: 380px; max-width: calc(100vw - 24px); max-height: calc(100% - 16px);
}
dialog[open] { display: flex; flex-direction: column; }
dialog::backdrop { background: #0006; }
dialog h2 { flex-shrink: 0; font-size: 1.1em; margin: 0 0 12px; }
.link-fields { min-height: 0; overflow: auto; }
dialog label, dialog input { display: block; width: 100%; }
dialog label { font-size: .85em; } dialog input { font-size: 16px; border: 1px solid var(--border, GrayText); border-radius: 8px; padding: 8px; background: var(--surface, Canvas); }
.dialog-actions { flex-shrink: 0; display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; }
.dialog-actions button { padding: 0 16px; background: var(--surface, ButtonFace); }
#apply-link { color: var(--accent, Highlight); font-weight: 600; }
#link-error { font-size: .8em; } #link-error:empty { display: none; }
@media (max-width: 380px) { .mode-label { display: none; } #document { padding: 16px 16px calc(16px + var(--document-bottom-inset, 0px)); } }
@media (max-width: 360px) { summary span { display: none; } }
@media (max-height: 260px) {
    :root { --toolbar-height: 48px; } nav { padding: 0 4px; }
    #document { padding: 4px 12px 16px; }
    dialog { padding: 8px; } dialog h2 { display: none; }
    .dialog-actions { margin-top: 4px; }
}
@media (max-height: 180px) {
    .format-menu { top: 0; left: 4px; right: 112px; max-height: 100%; padding: 4px; gap: 4px; }
}
@media (max-height: 160px) {
    :root { --toolbar-height: 0px; }
    nav { position: absolute; top: 0; right: 4px; width: 44px; height: 44px; padding: 0; border: 0; }
    nav > .icon-button, nav > .mode-label, nav summary span { display: none; }
    nav summary { width: 44px; padding: 0; background: var(--surface, ButtonFace); }
    #document { padding: 4px 56px 4px 12px; }
    #document h1, #document [data-live-heading="1"] { font-size: min(2em, calc(80vh - 6.4px)); font-size: min(2em, calc(80dvh - 6.4px)); }
    #document h2, #document [data-live-heading="2"] { font-size: min(1.55em, calc(80vh - 6.4px)); font-size: min(1.55em, calc(80dvh - 6.4px)); }
    #document h3, #document [data-live-heading="3"] { font-size: min(1.25em, calc(80vh - 6.4px)); font-size: min(1.25em, calc(80dvh - 6.4px)); }
    .compact-formatting { display: flex; flex-wrap: wrap; gap: 4px; }
    .format-menu { right: 56px; }
    dialog[open] { flex-direction: row; align-items: center; gap: 6px; padding: 4px; max-height: 100%; max-width: 100%; width: 100%; }
    .link-fields { flex: 1; min-width: 0; }
    dialog label { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
    .dialog-actions { margin: 0; gap: 4px; }
    .dialog-actions button { padding: 0 8px; }
}
'''

# The native viewport follows the system keyboard, including docked/folded layouts.
# Hardware keyboards retain the same formatting row while the document has focus.
EDITOR_CSS += r'''
nav { order: 3; display: none; }
body.editing nav { display: flex; }
#document { order: 1; }
#notice { order: 2; }
.format-menu { top: auto; bottom: var(--toolbar-height); }
/* An Android document route draws beneath the system bar (mobile/documents/area.py):
   the formatting row, shown below the document while editing, keeps clear of it. */
body.editing { padding-bottom: var(--document-bottom-inset, 0px); }
body.editing #document { padding-bottom: 32px; }
body.editing .format-menu { bottom: calc(var(--toolbar-height) + var(--document-bottom-inset, 0px)); }
'''

EDITOR_CSS += r'''
body.laptop-writing #document { flex: 0 1 var(--writing-height); max-height: var(--writing-height); }
body.laptop-writing nav { margin-top: auto; }
@media(max-height:160px){
    :root{--toolbar-height:44px}
    nav{position:static;width:auto;height:44px;padding:0 4px;flex:0 0 44px}
    nav>.icon-button{display:inline-flex}
    nav>.mode-label{display:none}
    #document{padding:4px 12px}
    .compact-formatting{display:none}
    .format-menu{top:auto;bottom:44px;left:4px;right:4px;max-height:calc(100% - 44px)}
}
'''
