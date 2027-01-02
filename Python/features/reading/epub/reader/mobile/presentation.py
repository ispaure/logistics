"""Offline EPUB WebView, safe internal navigation and UTF-16 text anchors."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from urllib.parse import unquote, urlsplit, parse_qs
from uuid import uuid4
import toga
from commonUtils.ui.native.inline_html import set_inline_html
from toga.style import Pack

# Executed through the native evaluation API, never supplied by the book.
# Book scripts stay stripped and CSP continues to disallow scripts/resources.
SCRIPT = r'''
(() => {
 const options = OPTIONS;
 const marker = document.querySelector('meta[name="logistics-reader-root"]');
 if (!marker || marker.content !== options.root) return;
 // Native load-completion callbacks can repeat for the retained document.
 // Its live passage/selection may be newer than the host's last checkpoint.
 if (window.reader && window.reader.root === options.root && !window.reader.disposed) return;
 if (window.reader && window.reader.dispose) window.reader.dispose();
 const pages = document.createElement('div');
 pages.dataset.logisticsPages='';
 while(document.body.firstChild) pages.appendChild(document.body.firstChild);
 const viewport=document.createElement('div');viewport.appendChild(pages);document.body.appendChild(viewport);
 Object.assign(viewport.style,{overflow:'hidden',position:'relative',width:'100%'});
 document.documentElement.style.overflow='hidden';
 Object.assign(document.body.style,{overflow:'hidden',height:'100vh',boxSizing:'border-box'});
 Object.assign(pages.style,{columnFill:'auto',columnGap:'0px',position:'relative'});
 let motionEnabled=options.motion!==false, suspended=!!options.suspended;
 const usableViewport=()=>innerWidth>32 && innerHeight>32;
 let page=0, pageWidth=1, pageCount=1, columns=1, stride=1, viewportWidth=1, geometry=null, touch=null, disposed=false, pageAnimation=null;
 const stopMotion=()=>{if(pageAnimation){pageAnimation.cancel();pageAnimation=null;}};
 const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
 const motionChanged=()=>{if(!motionEnabled || reducedMotion.matches || document.getElementById('logistics-eink'))stopMotion();};
 reducedMotion.addEventListener('change',motionChanged);
 const contrastObserver=new MutationObserver(motionChanged);
 contrastObserver.observe(document.head,{childList:true,subtree:true});
 const originalMaxWidth=getComputedStyle(document.body).maxWidth;
 const fitImages=root=>{
   for(const image of root.querySelectorAll('img')){
     let vertical=0;
     // Cover rasters commonly sit inside a paragraph or figure. Its spacing
     // consumes column height too, even when the image itself would fit.
     for(let box=image;box && box!==root;box=box.parentElement){
       const css=getComputedStyle(box);
       vertical+=['marginTop','marginBottom','paddingTop','paddingBottom','borderTopWidth','borderBottomWidth']
         .reduce((sum,key)=>sum+(parseFloat(css[key])||0),0);
     }
     // The image's outer box must fit a column, including reader spacing.
     Object.assign(image.style,{maxHeight:Math.max(1,parseFloat(pages.style.height)-vertical)+'px',
       maxWidth:'100%',objectFit:'contain',breakInside:'avoid'});
   }
 };
 const lastPage=()=>Math.floor((pageCount-1)/columns)*columns;
 const layout=()=>{
   stopMotion();
   const css=getComputedStyle(document.body);
   const padLeft=parseFloat(css.paddingLeft), padRight=parseFloat(css.paddingRight);
   const height=Math.max(1,innerHeight-parseFloat(css.paddingTop)-parseFloat(css.paddingBottom));
   // A fold is measured in this WebView's coordinates, not the whole window.
   const folded=geometry && geometry.seam>0 && geometry.seam<1;
   columns=(folded || (innerWidth>=700 && innerHeight>=480 && innerWidth>innerHeight))?2:1;
   document.body.style.maxWidth=columns===2?'none':originalMaxWidth;
   let gap=0, origin=padLeft;
   if(columns===2){
     const center=folded?geometry.seam*innerWidth:innerWidth/2;
     const crease=folded?geometry.gap*innerWidth:0;
     gap=crease+padLeft+padRight;
     const maximum=parseFloat(originalMaxWidth);
     pageWidth=Math.max(1,Math.min(center-crease/2-padLeft-padRight,
       innerWidth-center-crease/2-padLeft-padRight,
       Number.isFinite(maximum)?maximum-padLeft-padRight:Infinity));
     origin=center-gap/2-pageWidth;
   } else pageWidth=Math.max(1,document.body.clientWidth-padLeft-padRight);
   stride=pageWidth+gap;viewportWidth=columns*pageWidth+(columns-1)*gap;
   viewport.style.marginLeft=(origin-padLeft)+'px';viewport.style.width=viewportWidth+'px';
   pages.style.width=viewportWidth+'px';pages.style.columnWidth=pageWidth+'px';
   pages.style.columnGap=gap+'px';pages.style.columnCount=String(columns);
   pages.style.height=height+'px';viewport.style.height=pages.style.height;
   fitImages(pages);
   pageCount=Math.max(1,Math.ceil((pages.scrollWidth+gap-1)/stride));
 };
 const place=value=>{stopMotion();page=Math.max(0,Math.min(lastPage(),Math.floor(value/columns)*columns));pages.style.transform='translateX('+(-page*stride)+'px)';scrollTo(0,0);};
 layout();
 let anchor = options.offset, selectedCache = null, speechRange = null, speechAnchor = null;
 // Inert chapter text is immutable for this bridge's lifetime. Index once.
 let textNodes = [], textEnds = [], textStarts = new WeakMap();
 const walk = document.createTreeWalker(pages, NodeFilter.SHOW_TEXT);
 let node, length = 0;
 while ((node = walk.nextNode())) {
   textStarts.set(node, length); length += node.length;
   textNodes.push(node); textEnds.push(length);
 }
 const point = (offset, end=false) => {
   const value = Math.max(0, offset);
   let lo=0, hi=textEnds.length;
   while(lo<hi) {
     const mid=(lo+hi)>>>1;
     if(end ? textEnds[mid]<value : textEnds[mid]<=value) lo=mid+1; else hi=mid;
   }
   if(lo<textNodes.length) return [textNodes[lo], value-(lo ? textEnds[lo-1] : 0)];
   return textNodes.length ? [textNodes.at(-1), textNodes.at(-1).length] : null;
 };
 const layoutKey=()=>{
   const css=getComputedStyle(pages);
   return JSON.stringify([pageWidth,stride,columns,pages.style.height,css.fontFamily,css.fontSize,
     css.lineHeight,css.letterSpacing,css.textAlign]);
 };
 const notify = (action, value, wheelTime=null) => {
   window.location.href = options.root + action + '?offset=' + value + '&end=' + (page===lastPage() ? '1' : '0')+
     '&page='+page+'&pages='+pageCount+'&columns='+columns+'&layout='+encodeURIComponent(layoutKey())+
     (wheelTime===null?'':'&wheelTime='+Math.round(wheelTime));
 };
 const visible = (middle=false) => {
   if(pageAnimation && pageAnimation.playState==='running')return anchor;
   let total = 0, first = null, last = null;
   const left=viewport.getBoundingClientRect().left, right=left+viewportWidth;
   for (const node of textNodes) {
     if (!node.length) continue;
     const range = document.createRange(); range.selectNodeContents(node);
     const rects = [...range.getClientRects()];
     if(first!==null && rects.length && rects.every(r=>r.left>=right-1)) break;
     if (rects.some(r => r.right > left+1 && r.left < right-1 && r.bottom > 0 && r.top < innerHeight)) {
       let lo = 0, hi = node.length;
       while (lo < hi) {
         const mid = Math.floor((lo+hi)/2);
         range.setStart(node, mid); range.setEnd(node, Math.min(mid+1,node.length));
         if (range.getBoundingClientRect().right <= left+1) lo = mid+1; else hi = mid;
       }
       if(!middle) return total + lo;
       if(first===null) first=total+lo;
       lo=0;hi=node.length;
       while(lo<hi){
         const mid=Math.floor((lo+hi)/2);
         range.setStart(node,mid);range.setEnd(node,mid+1);
         if(range.getBoundingClientRect().left<right-1)lo=mid+1;else hi=mid;
       }
       last=total+lo;
     }
     total += node.length;
   }
   return first===null ? anchor : Math.floor((first+last)/2);
 };
 const seek = (offset, end=null) => {
   stopMotion();
   const p = point(offset); if (!p) return;
   selectedCache = end !== null ? {start:offset,end} : null;
   anchor = Math.max(0, offset);
   const r = document.createRange(); r.setStart(...p); r.collapse(true);
   // The previous translation belongs to the old column stride. Measure in
   // untransformed chapter coordinates after every reflow, including resize
   // bursts from native chrome, safe-area and split-pane changes.
   place(0);
   const left=viewport.getBoundingClientRect().left;
   place(offset>=length ? lastPage() : Math.floor((r.getBoundingClientRect().left-left+.5)/stride));
   const selection = getSelection(); selection.removeAllRanges();
   if (end !== null) {const q=point(end,true); if(q){r.setEnd(...q);selection.addRange(r);}}
 };
 const selectedRange = () => {
     const s = getSelection();
     if (!s || !s.rangeCount || s.isCollapsed) return null;
     const r = s.getRangeAt(0), before = document.createRange();
     if(speechRange && r.startContainer===speechRange.startContainer && r.startOffset===speechRange.startOffset &&
        r.endContainer===speechRange.endContainer && r.endOffset===speechRange.endOffset) return null;
     if (!document.body.contains(r.commonAncestorContainer)) return null;
     before.selectNodeContents(document.body); before.setEnd(r.startContainer,r.startOffset);
     const start = textStarts.has(r.startContainer) ? textStarts.get(r.startContainer)+r.startOffset : before.toString().length;
     return {start, end:start+r.toString().length};
 };
 const clearSelectionCache = () => {selectedCache=null;};
 const rememberSelection = () => {const range=selectedRange();if(range) selectedCache=range;};
 const resized = () => {
   if(suspended || !usableViewport()) return;
   const range=selectedRange() || selectedCache;
   layout();
   if(speechAnchor!==null) {
     seek(speechAnchor);
     if(speechRange) getSelection().addRange(speechRange);
   }
   else if(range) seek(range.start,range.end);
   else seek(anchor);
   notify('position',anchor);
 };
 // Book content can contain its own scroll areas and interactive elements.
 // Scroll remains with the innermost area for the whole burst, including at its edge.
 const interactive=target=>target instanceof Element &&
   (target.isContentEditable || target.closest('input,textarea,select,button,a[href],[role="textbox"]'));
 const innerScroll=(target,horizontal)=>{
   for(let element=target;element instanceof Element && element!==pages;element=element.parentElement){
     const overflow=getComputedStyle(element)[horizontal?'overflowX':'overflowY'];
     if((overflow==='auto' || overflow==='scroll') &&
        (horizontal ? element.scrollWidth>element.clientWidth : element.scrollHeight>element.clientHeight))return true;
   }
   return false;
 };
 const touchStart=e=>{
   const t=e.touches.length===1 && !interactive(e.target)?e.touches[0]:null;
   touch=t?{x:t.clientX,y:t.clientY,target:e.target}:null;
 };
 const touchMove=e=>{
   if(e.touches.length!==1){touch=null;return;}
   if(!touch || selectedRange())return;
   const t=e.touches[0];
   if(!innerScroll(touch.target,Math.abs(t.clientX-touch.x)>Math.abs(t.clientY-touch.y)))e.preventDefault();
 };
 const cancelTouch=()=>{touch=null;};
 const touchEnd=e=>{
   const start=touch;cancelTouch();
   if(!start || selectedRange())return;
   const t=e.changedTouches[0],dx=t.clientX-start.x,dy=t.clientY-start.y;
   if(Math.abs(dx)>45 && Math.abs(dx)>Math.abs(dy)*1.3 && !innerScroll(start.target,true))window.reader.turn(dx<0?1:-1);
 };
 let wheelTime=options.wheelTime || -Infinity,wheelDelta=0,wheelAxis=null,wheelUsed=!!options.wheelTime;
 const resetWheel=()=>{wheelTime=-Infinity;wheelDelta=0;wheelAxis=null;wheelUsed=false;};
 const wheel=e=>{
   if(e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey)return;
   const x=Math.abs(e.deltaX),y=Math.abs(e.deltaY);
   if(!x && !y)return;
   const time=performance.timeOrigin+e.timeStamp;
   if(time-wheelTime>220)resetWheel();
   wheelTime=time;
   const horizontal=x>y;
   if(wheelAxis===null && Math.max(x,y)>Math.min(x,y)*1.3)wheelAxis=horizontal;
   const axis=wheelAxis ?? horizontal;
   if(interactive(e.target) || innerScroll(e.target,axis)){wheelUsed=true;return;}
   if(selectedRange() || suspended){wheelUsed=true;return;}
   e.preventDefault();
   if(wheelUsed || wheelAxis===null || horizontal!==axis)return;
   const delta=(axis?e.deltaX:e.deltaY)*(e.deltaMode===1?16:e.deltaMode===2?innerHeight:1);
   // Reversals discard the old partial motion. Latch after one turn until
   // the burst goes quiet so diagonal samples and momentum cannot turn twice.
   wheelDelta=Math.sign(delta)===Math.sign(wheelDelta)?wheelDelta+delta:delta;
   if(Math.abs(wheelDelta)<48)return;
   wheelUsed=true;
   window.reader.turn(Math.sign(wheelDelta),wheelTime);
 };
 const key=e=>{
   if(e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey ||
      interactive(e.target) || selectedRange() || suspended)return;
   const previous=['ArrowLeft','PageUp'].includes(e.key);
   if(!previous && !['ArrowRight','PageDown',' '].includes(e.key))return;
   if(innerScroll(e.target,e.key.startsWith('Arrow')))return;
   e.preventDefault();
   if(!e.repeat)window.reader.turn(previous?-1:1);
 };
 document.addEventListener('touchstart',touchStart,{passive:true});
 document.addEventListener('touchmove',touchMove,{passive:false});
 document.addEventListener('touchend',touchEnd);
 document.addEventListener('touchcancel',cancelTouch);
 document.addEventListener('wheel',wheel,{passive:false});document.addEventListener('keydown',key);
 let measurement=null, measureEpoch=0;
 const measureNodes=new Set();
 window.reader = {
   root: options.root,
   get disposed() {return disposed;},
   speechSource: () => ({selection:selectedRange() || selectedCache, offset:visible()}),
   selection: () => selectedRange() || selectedCache,
   highlight: (start, end) => {
     if (window.CSS && CSS.highlights) {
       const previous=CSS.highlights.get('logistics-speech');
       if(previous) previous.clear();
       CSS.highlights.delete('logistics-speech');
     }
     if (start < 0) {getSelection().removeAllRanges();selectedCache=null;speechRange=null;speechAnchor=null;return;}
     speechAnchor=start;
     seek(start);
     notify('position',anchor);
     const p=point(start), q=point(end,true);if(!p || !q)return;
     const r=document.createRange();r.setStart(...p);r.setEnd(...q);
     if(window.CSS && CSS.highlights && window.Highlight) {
       if(!document.getElementById('logistics-speech-style')) {
         const style=document.createElement('style');style.id='logistics-speech-style';
         style.textContent='::highlight(logistics-speech){background:#ffcf40;color:#151515}';
         document.head.appendChild(style);
       }
       CSS.highlights.set('logistics-speech',new Highlight(r));
     } else {speechRange=r;getSelection().addRange(r);}
     notify('position',anchor);
   },
   setMotion: value => {motionEnabled=!!value;motionChanged();},
   setGeometry: value => {if(JSON.stringify(value)!==JSON.stringify(geometry)){geometry=value;resized();}},
   pagination: () => ({index:page,count:pageCount,width:pageWidth,columns,stride,
     left:viewport.getBoundingClientRect().left,gap:stride-pageWidth,anchor}),
   measure: (html,id) => {
     for(const root of measureNodes){root.replaceChildren();root.remove();}measureNodes.clear();
     const token=++measureEpoch,key=layoutKey();
     measurement={id,layout:key,done:false};
     const root=pages.cloneNode(false);
     root.inert=true;
     Object.assign(root.style,{position:'fixed',left:'-100000px',top:'0',transform:'none',visibility:'hidden',pointerEvents:'none'});
     const chapter=new DOMParser().parseFromString(html,'text/html');
     while(chapter.body.firstChild)root.appendChild(chapter.body.firstChild);
     viewport.appendChild(root);measureNodes.add(root);
     fitImages(root);
     (async()=>{
       let timeout;
       try{
         await Promise.race([
           Promise.all([...root.querySelectorAll('img')].map(img=>img.complete?Promise.resolve():new Promise(resolve=>{
             img.addEventListener('load',resolve,{once:true});img.addEventListener('error',resolve,{once:true});
           }))),
           new Promise((resolve,reject)=>{timeout=setTimeout(()=>reject(Error('Image counting timed out')),5000);})
         ]);
         await document.fonts.ready;
         if(disposed || token!==measureEpoch)return;
         if(key!==layoutKey())throw Error('Reading layout changed');
         const gap=stride-pageWidth;
         measurement={id,layout:key,done:true,count:Math.max(1,Math.ceil((root.scrollWidth+gap-1)/stride))};
       }catch(error){if(!disposed && token===measureEpoch)measurement={id,layout:key,done:true,error:String(error)};}
       finally{clearTimeout(timeout);root.remove();measureNodes.delete(root);}
     })();
   },
   measurement: () => measurement,
   seekPage: value => {place(value);anchor=visible(true);notify('position',anchor);},
   seek: (offset,end=null) => {seek(offset,end);notify('position',anchor);},
   suspend: () => {suspended=true;cancelTouch();resetWheel();stopMotion();},
   resume: () => {
     if(disposed || !viewport.isConnected || !pages.isConnected)return false;
     suspended=false;resized();return true;
   },
   turn: (direction, wheelTime=null) => {
     if(suspended || !usableViewport())return;
     selectedCache=null;getSelection().removeAllRanges();
     if ((direction>0 && page===lastPage()) || (direction<0 && page===0)) {
       notify(direction>0?'next':'previous',visible(),wheelTime); return;
     }
     const previous=page;
     place(page+(direction>0?columns:-columns));
     // Measure the destination before starting visual motion so saved passage
     // anchors never describe an interpolated position between two pages.
     anchor=visible(true);notify('position',anchor);
     if(motionEnabled && !document.getElementById('logistics-eink') && !reducedMotion.matches){
       pageAnimation=pages.animate([{transform:'translateX('+(-previous*stride)+'px)'},
         {transform:'translateX('+(-page*stride)+'px)'}],{duration:220,easing:'ease-out'});
     }
   },
   dispose: () => {disposed=true;measureEpoch++;for(const root of measureNodes){root.replaceChildren();root.remove();}measureNodes.clear();stopMotion();contrastObserver.disconnect();reducedMotion.removeEventListener('change',motionChanged);textNodes=[];textEnds=[];textStarts=new WeakMap();if(viewport.isConnected){while(pages.firstChild) viewport.before(pages.firstChild);viewport.remove();}document.removeEventListener('touchstart',touchStart);document.removeEventListener('touchmove',touchMove);document.removeEventListener('touchend',touchEnd);document.removeEventListener('touchcancel',cancelTouch);document.removeEventListener('wheel',wheel);document.removeEventListener('keydown',key);removeEventListener('resize',resized);document.removeEventListener('selectionchange',rememberSelection);removeEventListener('pointerdown',clearSelectionCache);selectedCache=null;}
 };
 addEventListener('resize',resized);
 document.addEventListener('selectionchange',rememberSelection);addEventListener('pointerdown',clearSelectionCache);
 // Images can settle after the reader has already turned or spoken a page.
 Promise.all([...document.images].map(i => i.complete ? Promise.resolve() : new Promise(r => {
   i.addEventListener('load',r,{once:true});i.addEventListener('error',r,{once:true});
 }))).then(() => {if(!disposed) resized();});
 seek(options.offset);
 requestAnimationFrame(() => {if(!disposed) notify('position',anchor);});
})();
'''


class ChapterBridge:
    def __init__(self, view, *, root, offset=0, on_event=None, on_link=None, motion_enabled=True):
        self.view, self.root, self.offset = view, root, offset
        self.motion_enabled = bool(motion_enabled)
        self.on_event, self.on_link = on_event, on_link
        self.ready = False
        self.closed = False
        self.native_pagination = False
        self.input_suspended = False
        self.at_end = False
        self.wheel_time = None
        self.geometry_provider = None
        self.geometry = None
        self.pagination_state = None
        self.on_pagination = None
        self.pagination_task = None
        self.pagination_cleanup = None

    def loaded(self, widget, **kwargs):
        if self.closed:
            return
        self.ready = True
        options = json.dumps(dict(root=self.root, offset=self.offset, motion=self.motion_enabled,
                                  suspended=self.input_suspended, wheelTime=self.wheel_time))
        self.view.evaluate_javascript(SCRIPT.replace('OPTIONS', options, 1))
        refresh_chapter_skin(self.view)
        self.refresh_geometry(force=True)

    def refresh_geometry(self, *, force=False):
        if self.closed or self.geometry_provider is None:
            return
        geometry = self.geometry_provider()
        if force or geometry != self.geometry:
            self.geometry = geometry
            if self.ready:
                self.view.evaluate_javascript('window.reader && window.reader.setGeometry(' +
                                              json.dumps(geometry) + ')')

    def set_motion_enabled(self, enabled):
        enabled = bool(enabled)
        if self.motion_enabled != enabled:
            self.motion_enabled = enabled
            if self.ready and not self.closed:
                self.view.evaluate_javascript('window.reader && window.reader.setMotion(' +
                                              json.dumps(enabled) + ')')

    def navigation(self, widget, url, **kwargs):
        if self.closed:
            return False
        # WKWebView requests its internal blank bootstrap before committing
        # loadHTMLString's base URL. Keep that inert navigation alive only
        # while the new trusted chapter is loading.
        if url == 'about:blank' and not self.ready:
            return True
        if url.startswith(self.root):
            action = url[len(self.root):].split('?', 1)[0]
            try:
                offset = int(parse_qs(urlsplit(url).query)['offset'][0])
            except (KeyError, ValueError, IndexError):
                return False
            if self.input_suspended and action in {'next', 'previous'}:
                return False
            if action in {'position', 'next', 'previous'} and 0 <= offset <= 16 * 1024 * 1024:
                query = parse_qs(urlsplit(url).query)
                self.offset = offset
                self.at_end = query.get('end', ['0'])[0] == '1'
                if action in {'next', 'previous'}:
                    self.wheel_time = None
                    try:
                        candidate = int(query['wheelTime'][0])
                        if 0 < candidate < 10**14:
                            self.wheel_time = candidate
                    except (KeyError, ValueError, IndexError):
                        pass
                try:
                    page, count, columns = (int(query[key][0]) for key in ('page', 'pages', 'columns'))
                    layout = query['layout'][0]
                    if 0 <= page < count <= 10_000_000 and columns in (1, 2) and 0 < len(layout) <= 1024:
                        self.pagination_state = dict(index=page, count=count, columns=columns, layout=layout)
                        if self.on_pagination is not None:
                            self.on_pagination(self.pagination_state)
                except (KeyError, ValueError, IndexError):
                    pass
                if self.on_event:
                    self.on_event(action, offset)
        elif url.startswith('reader-link:') and self.on_link:
            self.on_link(unquote(url[len('reader-link:'):]))
        return False

    def seek(self, offset, end=None):
        if self.closed:
            return
        self.offset = offset
        if self.ready:
            self.view.evaluate_javascript(f'window.reader && window.reader.seek({int(offset)}, {json.dumps(end)})')

    def highlight(self, start, end):
        if not self.closed and self.ready:
            if start >= 0:
                self.offset = start
            self.view.evaluate_javascript(
                f'window.reader && window.reader.highlight({int(start)}, {int(end)})')

    def suspend_input(self):
        self.input_suspended = True
        if self.ready:
            self.view.evaluate_javascript('window.reader && window.reader.suspend()')

    def turn(self, direction):
        if self.input_suspended:
            return True
        if not self.ready:
            # Native WebViews report readiness asynchronously. A tap while
            # loading must not fall back to advancing an entire chapter.
            return self.native_pagination
        self.view.evaluate_javascript(f'window.reader && window.reader.turn({1 if direction > 0 else -1})')
        return True

    def dispose(self):
        if self.closed:
            return
        self.closed = True
        self.ready = False
        self.on_event = self.on_link = None
        self.on_pagination = None
        if self.pagination_cleanup is not None:
            self.pagination_cleanup()
        if self.pagination_task is not None:
            self.pagination_task.cancel()
            self.pagination_task = None
        self.view.evaluate_javascript('window.reader && window.reader.root === '
                                      + json.dumps(self.root) + ' && window.reader.dispose()')


def _bind_chapter_navigation(view, handler, backend):
    view.on_navigation_starting = handler
    if backend.startswith('toga_iOS.'):
        from toga.handlers import wrapped_handler
        # WKWebView consumes the returned decision itself. Toga's generic
        # cleanup also assigns WebView.url, rejecting the internal about:blank
        # bootstrap even though WebKit has already allowed that navigation.
        view._on_navigation_starting = wrapped_handler(view, handler)


def refresh_chapter_skin(view):
    bridge = getattr(view, '_chapter_bridge', None)
    if bridge is not None and bridge.ready and not bridge.closed:
        from services.skins.web import stylesheet, update_script
        active = bool(stylesheet())
        if active or getattr(bridge, 'skin_applied', False):
            view.evaluate_javascript(update_script())
        bridge.skin_applied = active


def chapter_view(content, view=None, *, offset=0, on_event=None, on_link=None, motion_enabled=True):
    if view is None:
        view = toga.WebView(style=Pack(flex=1))
    view.page_swipes_at_edges = True
    impl = getattr(view, '_impl', None)
    native = getattr(impl, 'native', None)
    from toga.platform import get_factory
    backend = get_factory().WebView.__module__ if native is not None else ''
    if backend.startswith(('toga_iOS.', 'toga_android.')):
        # The window colour, not white, until the chapter draws.
        from services.mobile_host import host_object
        host_object('paint_webview_background')(view)
    if backend.startswith('toga_iOS.'):
        # The reader host owns safe/title/footer clearances, including compact
        # vertical bars. WebKit must not reserve that space a second time.
        native.scrollView.contentInsetAdjustmentBehavior = 2  # never
        from commonUtils.ui.native.objc_properties import hide_scroll_edge_effects
        hide_scroll_edge_effects(native.scrollView)
        native.scrollView.scrollEnabled = False
        native.scrollView.bounces = False
        # A full paragraph gap can push the next line off a short page.
        # Keep type and heading spacing while saving space between paragraphs.
        compact_spacing = ('<style>@media (orientation:landscape) and (max-height:400px)'
                           '{[data-logistics-pages] p:has(+ p){margin-bottom:.75em}}</style>')
        content = content.replace('</head>', compact_spacing + '</head>', 1)
    elif backend.startswith('toga_android.'):
        native.setVerticalScrollBarEnabled(False)
        native.setHorizontalScrollBarEnabled(False)
        native.setOverScrollMode(2)
    previous = getattr(view, '_chapter_bridge', None)
    if previous:
        previous.dispose()
    root = 'https://logistics.invalid/' + uuid4().hex + '/'
    bridge = ChapterBridge(view, root=root, offset=offset, on_event=on_event, on_link=on_link, motion_enabled=motion_enabled)
    bridge.wheel_time = previous.wheel_time if previous else None
    bridge.native_pagination = backend.startswith(('toga_iOS.', 'toga_android.'))
    view._chapter_bridge = bridge
    from services.skins import media
    from services.skins.web import STYLE_ID, stylesheet

    if backend.startswith(('toga_iOS.', 'toga_android.')):
        media.follow(view, refresh_chapter_skin)
    skin = stylesheet()
    bridge.skin_applied = bool(skin)
    if skin:
        content = content.replace('</head>', f'<style id="{STYLE_ID}">{skin}</style></head>', 1)
    _bind_chapter_navigation(view, bridge.navigation, backend)
    view.on_webview_load = bridge.loaded
    content = content.replace('</head>', '<meta name="logistics-reader-root" content="' + root + '"></head>', 1)
    set_inline_html(view, root, content)
    return view


async def watch_width(*, alive, width, view, changed):
    """Keep rich content inside its current pane despite native minimum-size hints."""
    while alive():
        await changed()
        if not alive():
            return
        widget = view()
        available = max(1, int(width()))
        if widget.style.width != available:
            widget.style.width = available


def pane_width(widget, fallback, margin=0):
    """Measure the native pane, avoiding feedback from content's minimum width."""
    container = getattr(widget._impl, 'container', None)
    available = getattr(container, 'width', 0) or fallback
    parent = getattr(container, 'native_parent', None)
    if parent is not None:
        # Android's cached container width can retain its pre-mount minimum.
        available = container.scale_out(parent.getWidth()) or fallback
    return max(1, min(available, fallback) - margin)


async def speech_source(view, chapter, offset):
    """Read the native DOM selection without trusting arbitrary book callbacks."""
    selected = await view.evaluate_javascript('JSON.stringify(window.reader && window.reader.speechSource ? window.reader.speechSource() : null)')
    value = json.loads(selected) if isinstance(selected, str) else None
    if isinstance(value, dict) and 'selection' in value:
        visible = value.get('offset')
        if type(visible) is int and 0 <= visible <= chapter.length:
            offset = visible
        value = value['selection']
    if (isinstance(value, dict) and type(value.get('start')) is int and type(value.get('end')) is int
            and 0 <= value['start'] < value['end'] <= chapter.length):
        return chapter, value['start'], value['end']
    return chapter, offset, None


async def wait_chapter_ready(view):
    """Wait for this exact native document, rejecting retirement/replacement."""
    import asyncio
    bridge = view._chapter_bridge
    for _ in range(100):
        if bridge.closed or view._chapter_bridge is not bridge:
            return False
        if bridge.ready:
            return True
        await asyncio.sleep(.1)
    return False
