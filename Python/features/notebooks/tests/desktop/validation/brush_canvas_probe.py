"""Real WebEngine checks for both notebook presentations and brush pixels."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import base64
import json
from pathlib import Path

from commonUtils.ui import pyside as qt
from commonUtils.runtime.diagnostics import Severity, log
from features.notebooks.ink.brushes import BRUSHES, stroke_points
from features.notebooks.ink.web_canvas import editor_html
from features.notebooks.documents.notebook import Notebook
from features.notebooks.ink.commands import Editor
from features.notebooks.ink.mobile.surface import mobile_editor_html
from features.notebooks.desktop.workspace import QWebEngineView


CHECKS = r'''
(()=>{try{
const check=(value,message)=>{if(!value)throw Error(message)};
check(frameBatchedInk===expectedFrameBatching,'Wrong desktop/mobile paint scheduling');
check(getComputedStyle($('inkLayers')).isolation==='isolate','Live and saved ink must share an isolated blend group');
check(!ctx.getContextAttributes().desynchronized&&!draftCtx.getContextAttributes().desynchronized,
  'Page and draft must hand off ink in the same composited frame');
check(eraserKind==='partial'&&eraserRadius===16,'Partial eraser must be the default');
$('erase').click();
if (document.body.classList.contains('notebook-mobile')) {
  check(mode==='erase'&&!eraserDialog.open,'First mobile eraser tap must select only');
  $('erase').click();
}
check(mode==='erase'&&eraserDialog.open,'Eraser settings must open');
if(document.querySelector('#brushes')){
  const panel=eraserDialog.getBoundingClientRect(),anchor=$('erase').getBoundingClientRect();
  check(!eraserDialog.matches(':modal'),'Desktop eraser settings must not block the document');
  check(panel.width<=260&&panel.height<300&&Math.abs(panel.top-anchor.bottom-6)<1,'Desktop eraser settings must be a compact anchored dropdown');
  check(panel.left>=0&&panel.right<=innerWidth&&panel.bottom<=innerHeight,'Eraser dropdown must stay inside the viewport');
  check($('erase').getAttribute('aria-expanded')==='true','Open eraser dropdown must expose expanded state');
  $('erase').click();check(!eraserDialog.open,'Clicking eraser again must close the dropdown');
  $('erase').click();
  document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
  check(!eraserDialog.open&&mode==='erase'&&document.activeElement===$('erase'),'Escape must close settings, preserve eraser mode and return focus');
  $('erase').click();
  $('viewport').dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}));
  check(!eraserDialog.open&&mode==='erase','Outside pointer must dismiss settings without changing the tool');
  $('erase').click();
}
check(document.querySelectorAll('.eraser-sizes button svg').length===3,'Expected three eraser size previews');
$('eraserWhole').click();
document.querySelector('.eraser-sizes [data-radius="32"]').click();
check(eraserKind==='whole'&&eraserRadius===32,'Eraser controls did not change settings');
$('closeEraser').click();
$('erase').click();check(eraserDialog.open&&eraserKind==='whole','Pressing active eraser must reopen settings');
$('eraserPartial').click();
document.querySelector('.eraser-sizes [data-radius="16"]').click();
$('closeEraser').click();
// Exercise the actual shared pointer path, inspecting the queued command without sending it.
let originalSend=send,erased=null;send=action=>{erased=action};
let bounds=canvas.getBoundingClientRect(),event=(x,y)=>({pointerId:12345,pointerType:'pen',nativePen:true,
clientX:bounds.left+x/state.width*bounds.width,clientY:bounds.top+y/state.height*bounds.height,
pressure:.5,preventDefault(){}});
canvas.onpointerdown(event(100,100));canvas.onpointermove(event(200,200));finish(event(300,300));
send=originalSend;
check(erased?.op==='erase'&&erased.kind==='partial'&&erased.radius===16&&erased.points.length===3,'Pointer gesture lost eraser path, kind or size');
$('tool').onchange();
const before=JSON.stringify(state),samples=[[30,60,.15],[85,60,.85],[130,110,.85],[185,60,.4],[240,60,.7]];
const surface=document.createElement('canvas');surface.width=280;surface.height=150;const target=surface.getContext('2d');
const reset=()=>{target.clearRect(0,0,280,150);target.fillStyle='white';target.fillRect(0,0,280,150)};
const pixel=(x,y)=>Array.from(target.getImageData(x,y,1,1).data);
let signatures=[],controls=[];
const choose=tool=>{let button=document.querySelector('#brushes [data-value="'+tool+'"]')||document.querySelector('.brush-card[data-tool="'+tool+'"]');check(button,'Missing visual brush choice');button.click()};
const swatch=color=>document.querySelector('.swatch[data-value="'+color+'"],.swatch[data-color="'+color+'"]');
const checkColor=(color,message)=>check(chosenInk().color===color&&swatch(color)?.getAttribute('aria-pressed')==='true',message);
const pick=(tool,color)=>{
  swatch(color).click();
  check(busy&&queue[0]?.op==='brush-color'&&queue[0].tool===tool&&queue[0].color===color,'Color choice was not sent to host');
  window.notebookBrushColorUpdate('');
  check(!busy&&!queue.length,'Color choice acknowledgement did not release the queue');
};
choose(16);checkColor(6,'Marker did not restore its saved color');
choose(15);checkColor(0,'Ballpoint inherited Marker blue');pick(15,6);
choose(17);checkColor(0,'Fineliner inherited Ballpoint blue');pick(17,7);
choose(18);checkColor(13,'Highlighter must start with yellow');pick(18,-1);
choose(23);checkColor(1,'Shader must start with gray');
choose(15);checkColor(6,'Ballpoint did not restore blue');
choose(17);checkColor(7,'Fineliner did not restore red');
choose(18);checkColor(-1,'Highlighter did not restore orange');
render();checkColor(-1,'Page render reset the selected color');
for(let tool of Object.values(state.tools)){
choose(tool);
check($('width').options.length===(tool===18?1:3),'Wrong per-tool width choices');
const widthButtons=[...document.querySelectorAll('#widths [data-value],.widths [data-width]')];
check(widthButtons.filter(b=>!b.hidden&&b.style.display!=='none').length===(tool===18?1:3),'Wrong visible width buttons');
check(JSON.stringify(Array.from($('color').options,o=>Number(o.value)))===JSON.stringify(state.brushes[tool].colors),'Wrong brush palette '+tool);
check(document.querySelectorAll('.swatch').length===state.brushes[tool].colors.length,'Visual swatches out of sync '+tool);
for(let b of document.querySelectorAll('.swatch')){let choice=Number(b.dataset.value??b.dataset.color),dot=b.querySelector('circle')||b.querySelector('span')||b;let shown=(dot.tagName.toLowerCase()==='circle'?getComputedStyle(dot).fill:getComputedStyle(dot).backgroundColor).match(/\d+/g).slice(0,3).map(Number);check(shown.join(',')===swatchColor(tool,choice).join(','),'Swatch ignores brush RGBA '+tool+'/'+choice)}
if(tool===18)check(!$('color').querySelector('option[value="0"]'),'Black must not be a highlighter choice');
for(let width=1;width<=3;width++)check(JSON.stringify(strokePoints(samples,tool,width))===JSON.stringify(expected[tool][width]),'Preview/model widths differ '+tool+'/'+width);
controls.push({tool,colors:$('color').options.length,widths:$('width').options.length});
reset();let color=tool===18?13:tool===23?1:0;
const signatureSamples=brushFor(tool).texture?samples.map(([x,y])=>[x,y,.8]):samples;
line({tool,...nativeColor(tool,color),points:strokePoints(signatureSamples,tool,2)},target);
signatures.push(surface.toDataURL());
}
check(new Set(signatures).size===9,'Brush renderings must be distinct');
const tiltSamples=[[30,60,1],[55,60,1,.25],[85,60,1,.5],[110,60,1,2/3],[140,60,1,.9]];
check(strokePoints(tiltSamples,14,2).map(point=>point[3]).join(',')==='5.25,5.25,7.5,12,22','Pencil tilt width differs from the saved model');
check(strokePoints(tiltSamples,23,2).every(point=>point[3]===19.5),'Tilt must not change Shader width');
const previousInk=inkSettings;inkSettings={tool:14};
const pen=event(100,100);
check(Math.abs(coord({...pen,tiltX:45,tiltY:0})[3]-.5)<1e-8,'Pointer tilt was lost');
check(coord({...pen,nativeTilt:.75})[3]===.75&&coord(pen)[3]===0,'Android tilt or no-tilt fallback was lost');
inkSettings=previousInk;
// Bounded filtered ink must preserve the established full-surface raster,
// including transformed and edge-clipped strokes. Readback forces completion.
const boundedPaintbrush=clipPaintbrush;
try{
  for(const scale of [.5,1,2]){
    const ink={tool:12,color:0,points:strokePoints(samples,12,3)};
    reset();target.save();target.scale(scale,scale);clipPaintbrush=()=>{};
    line(ink,target);target.restore();const reference=surface.toDataURL();
    reset();target.save();target.scale(scale,scale);clipPaintbrush=boundedPaintbrush;
    line(ink,target);target.restore();
    check(surface.toDataURL()===reference,'Bounded paintbrush changed pixels at scale '+scale);
  }
}finally{clipPaintbrush=boundedPaintbrush}

reset();const red={tool:17,color:7,scale:9,points:[[30,60,.5,4],[240,60,.5,4]]};
line(red,target);let colorPixel=pixel(80,60);check(colorPixel[0]>colorPixel[1],'Color preview lost red');
check(pixel(80,66)[0]===255,'Point width was multiplied by thickness scale');
reset();line({tool:17,color:0,points:[[30,60,.5,4],[240,60,.5,20]]},target);check(pixel(225,66)[0]<80,'Imported variable point widths were discarded');
reset();line({tool:17,color:0,points:[[30,60,.5,0],[240,60,.5,0]]},target);check(pixel(80,60)[0]===255,'Zero-width imported ink acquired a default canvas width');
$('grayscale').checked=true;$('grayscale').dispatchEvent(new Event('change'));reset();line(red,target);let gray=pixel(80,60);
check(gray[0]===gray[1]&&gray[1]===gray[2]&&gray[0]<255,'Grayscale preview not gray');
check(JSON.stringify(state)===before,'Preview changed notebook state');
check(red.color===7,'Preview changed native red');
let orange=nativeColor(18,-1);check(orange.color===15&&orange.color_rgba===null,'Wrong measured native highlight color');
reset();line({tool:17,color:9,color_rgba:[255,0,0,255],points:[[30,60,.5,4],[240,60,.5,4]]},target);
check(pixel(80,60)[0]===pixel(80,60)[1],'RGBA bypassed grayscale');
$('grayscale').checked=false;$('grayscale').dispatchEvent(new Event('change'));reset();
check(inkColor(orange).rgb.join(',')==='255,195,140','Wrong native highlighter preview RGB');
reset();line({tool:18,...nativeColor(18,13),points:[[30,60,.5,26],[240,60,.5,26]]},target);
check(pixel(80,60).slice(0,3).join(',')==='255,237,117','Wrong legacy native highlighter yellow');
let shader={tool:23,...nativeColor(23,1),points:[[30,60,.5,30],[130,60,.5,30],[240,60,.5,30]]};line(shader,target);
let middle=pixel(130,60)[0],edge=pixel(80,60)[0];check(Math.abs(middle-edge)<=1,'Shader joins accumulate opacity');
line(shader,target);check(pixel(80,60)[0]<edge,'Separate shader strokes must build up');
check(state.brushes[23].colors.length===8&&!state.brushes[23].colors.includes(0)&&!state.brushes[23].colors.includes(2),'Shader must not offer black/white pen colors');
check(nativeColor(23,-1).color_rgba.join(',')==='254,178,0,115','Shader orange must use native color-specific alpha');
// Exercise streaming drawing, rather than only the final renderer. In
// particular, calligraphy widths must keep their incoming travel direction.
// Compare geometry at native resolution: fit-to-phone makes pencil grain
// subpixel-sized and magnifies rasterization differences between masks.
$('zoom').value='1';resize();
// All fixture ink fits in this rectangle. Full-page comparison canvases at
// high DPI waste hundreds of MiB and can make emulated Windows swap mid-test.
const pw=Math.ceil(280*canvas.width/state.width),ph=Math.ceil(150*canvas.height/state.height);
let previewErrors=[],previewWork=[],committedBrushes=[];
for(let tool of Object.values(state.tools)){
let color=tool===18?13:tool===23?1:0;
liveGraphitePressure=!!brushFor(tool).texture;
cancelPreview();
inkSettings={tool,color,width:3,layer:state.layers[0][0]};points=[];clearDraft();ctx.clearRect(0,0,state.width,state.height);
for(let sample of samples){
  points.push(sample);
  if(liveGraphitePressure)flushPreview();else preview(points.slice(-2));
}
let composed=document.createElement('canvas');composed.width=pw;composed.height=ph;let actual=composed.getContext('2d',{willReadFrequently:true});actual.drawImage(canvas,0,0);actual.globalCompositeOperation=draft.style.mixBlendMode||'source-over';actual.drawImage(draft,0,0);actual.globalCompositeOperation='destination-over';actual.fillStyle='white';actual.fillRect(0,0,pw,ph);
let expectedCanvas=document.createElement('canvas');expectedCanvas.width=pw;expectedCanvas.height=ph;let final=expectedCanvas.getContext('2d',{willReadFrequently:true});final.fillStyle='white';final.fillRect(0,0,pw,ph);final.setTransform(canvas.width/state.width,0,0,canvas.height/state.height,0,0);line({tool,...nativeColor(tool,color),points:strokePoints(samples,tool,3)},final);
let a=actual.getImageData(0,0,pw,ph).data,b=final.getImageData(0,0,pw,ph).data,inkPixels=0,badPixels=0,totalError=0,totalInk=0;
for(let i=0;i<a.length;i+=4){if(a[i]<250||a[i+1]<250||a[i+2]<250||b[i]<250||b[i+1]<250||b[i+2]<250){inkPixels++;for(let c=0;c<3;c++){totalError+=Math.abs(a[i+c]-b[i+c]);totalInk+=255-b[i+c]}if(Math.max(Math.abs(a[i]-b[i]),Math.abs(a[i+1]-b[i+1]),Math.abs(a[i+2]-b[i+2]))>25)badPixels++}}
let error=totalError/Math.max(1,totalInk);previewErrors.push({tool,error,edgeDifferences:badPixels/Math.max(1,inkPixels)});check(error<.18,'Streaming/saved brush mismatch '+tool+': '+error);
if(!['fineliner','ballpoint'].includes(brushFor(tool).family)){
ctx.fillStyle='#789abc';ctx.fillRect(20,40,160,50);
let reference=document.createElement('canvas');reference.width=pw;reference.height=ph;let overlay=reference.getContext('2d',{willReadFrequently:true});overlay.drawImage(canvas,0,0);overlay.globalCompositeOperation=draft.style.mixBlendMode||'source-over';overlay.drawImage(draft,0,0);overlay.globalCompositeOperation='destination-over';overlay.fillStyle='white';overlay.fillRect(0,0,pw,ph);
let painted=overlay.getImageData(0,0,pw,ph).data;
let original=geometry,replayed=0;geometry=(...args)=>{replayed++;return original(...args)};
try{commitDraft(tool)}finally{geometry=original}
check(replayed===0,'Pen-up rebuilt completed geometry '+tool);
let committed=document.createElement('canvas');committed.width=pw;committed.height=ph;let result=committed.getContext('2d',{willReadFrequently:true});result.fillStyle='white';result.fillRect(0,0,pw,ph);result.drawImage(canvas,0,0);
let pixels=result.getImageData(0,0,pw,ph).data;
let changed=0,maxDifference=0,firstDifference=null;for(let i=0;i<painted.length;i++){
let difference=Math.abs(painted[i]-pixels[i]);maxDifference=Math.max(maxDifference,difference);
if(difference>1){changed++;firstDifference??={x:Math.floor(i/4)%pw,y:Math.floor(Math.floor(i/4)/pw),channel:i%4,before:painted[i],after:pixels[i]}}
}
check(!changed,'Pen-up changed painted brush pixels '+JSON.stringify({tool,changed,maxDifference,firstDifference}));
check(draftCount===0&&draftBounds===null,'Pen-up retained draft geometry '+tool);committedBrushes.push(tool);
}
// Instrument geometry work after 2,000 samples. A move must touch only the
// trailing segment, not replay the entire active stroke or saved scene.
points=Array.from({length:2000},(_,i)=>[30+i/20,60+Math.sin(i/20)*10,.6]);clearDraft();cancelPreview();
if(liveGraphitePressure)flushPreview();else preview(points);
let original=geometry,originalTrail=graphiteTrail,touched=0;
geometry=(target,p,...rest)=>{touched+=p.length;original(target,p,...rest)};
graphiteTrail=(target,p,...rest)=>{touched+=p.length;originalTrail(target,p,...rest)};
try{
  points.push([131,65,.6]);
  if(liveGraphitePressure)flushPreview();else preview(points.slice(-2));
}finally{geometry=original;graphiteTrail=originalTrail}
check(touched<=(liveGraphitePressure?3:2),'Preview work grows with stroke length '+tool);previewWork.push({tool,touched});
}
liveGraphitePressure=false;
// A burst keeps every pressure sample but paints once, including a forced
// final flush when pen-up precedes the scheduled animation frame.
points=[];inkSettings={tool:17,color:0,width:2,layer:state.layers[0][0]};cancelPreview();
let paint=preview,paints=0;preview=(...args)=>{paints++;return paint(...args)};
try{let box=canvas.getBoundingClientRect();for(let i=0;i<100;i++)sample({clientX:box.left+(30+i)*box.width/state.width,clientY:box.top+60*box.height/state.height,pointerType:'pen',pressure:i/100});check(paints===0&&points.length===100,'Input burst painted eagerly or discarded samples');flushPreview();check(paints===1&&previewFrame===null&&previewCount===100,'Pen-up failed to flush all samples');flushPreview();check(paints===1,'Final preview painted twice');check(points[99][2]===.99,'Frame batching lost pressure')}finally{preview=paint;cancelPreview()}
points=[];inkSettings=null;pendingInk={tool:23,...nativeColor(23,7),points:[[30,60,.6,20],[240,60,.6,20]]};draw();
let x=Math.round(80*canvas.width/state.width),y=Math.round(60*canvas.height/state.height);
let pendingColor=ctx.getImageData(x,y,1,1).data;check(pendingColor[0]>pendingColor[1],'Pending completed stroke lost on redraw');
$('grayscale').checked=true;$('grayscale').dispatchEvent(new Event('change'));let pendingGray=ctx.getImageData(x,y,1,1).data;
check(pendingGray[0]===pendingGray[1]&&pendingGray[1]===pendingGray[2]&&pendingGray[3]>0,'Pending stroke lost when switching preview');
$('grayscale').checked=false;$('grayscale').dispatchEvent(new Event('change'));window.notebookUpdate(state);
check(pendingInk===null&&ctx.getImageData(x,y,1,1).data[3]===0,'Acknowledgement did not retire pending preview');
// Eraser patches retain overlapping colors, translucent/blurred nibs and order
// while omitting the unchanged stroke payload from the acknowledgement.
const eraseState=state.strokes,eraseLayer=state.layers[0][0];
for(const tool of Object.values(state.tools)){
  const color=tool===18?13:tool===23?1:7;
  const old={id:'cut',layer:eraseLayer,tool,...nativeColor(tool,color),points:[[30,60,.5,12.25],[240,60,.5,12.25]]};
  const under={id:'under',layer:eraseLayer,tool:17,color:6,points:[[30,65,.5,4],[240,65,.5,4]]};
  const left={...old,points:[[30,60,.5,12.25],[90,60,.5,12.25]]};
  const right={...old,id:'right',points:[[170,60,.5,12.25],[240,60,.5,12.25]]};
  state.strokes=[under,old];draw();
  pendingErase={points:[[130.1,30.2,.5],[130.1,90.2,.5]],radius:32};previewErase(pendingErase.points,32);
  window.notebookInkUpdate({order:['under','cut','right'],strokes:[left,right],undo:true,redo:false,save_status:'Saved'});
  const patched=ctx.getImageData(0,0,pw,ph).data;draw();const full=ctx.getImageData(0,0,pw,ph).data;
  let differences=0,maxDifference=0,firstDifference=null;
  patched.forEach((v,i)=>{if(v!==full[i]){differences++;maxDifference=Math.max(maxDifference,Math.abs(v-full[i]));firstDifference??=[(i/4|0)%pw,(i/4/pw|0),v,full[i]]}});
  check(!differences,'Eraser patch differs from full redraw '+JSON.stringify({tool,differences,maxDifference,firstDifference}));
  check(state.strokes[0]===under,'Eraser patch replaced unchanged ink '+tool)
}
state.strokes=eraseState;draw();
// Contact sheet generated by the real renderer, at native canvas coordinates.
// Android's canvas fallback paints its first delivered move packet directly,
// then resumes frame coalescing without dropping samples.
const wasBatched=frameBatchedInk, sendBeforeAndroid=send, busyBeforeAndroid=busy;
frameBatchedInk=true;
choose(14);
const androidRect=canvas.getBoundingClientRect();
const androidEvent=(x, pressure)=>({pointerId:22660,pointerType:'pen',nativePen:true,androidPen:true,pressure,
  clientX:androidRect.left+x/state.width*androidRect.width,clientY:androidRect.top+60/state.height*androidRect.height,
  preventDefault(){}});
let androidStroke;
send=action=>{androidStroke=action;busy=true};
canvas.onpointerdown(androidEvent(31,.1));
canvas.onpointermove({...androidEvent(42,.4),getCoalescedEvents:()=>[androidEvent(36,.2)]});
check(previewFrame===null&&previewCount===3,'First Android fallback packet waited for a frame');
canvas.onpointermove(androidEvent(49,.6));
const coalesced=previewFrame;
canvas.onpointermove(androidEvent(55,.8));
check(coalesced!==null&&previewFrame===coalesced&&previewCount===3,'Later packets did not coalesce');
finish(androidEvent(59,0));
check(androidStroke?.op==='stroke'&&androidStroke.points.map(point=>point[2]).join(',')==='0.1,0.2,0.4,0.6,0.8,0.8',
  'Native pen release must keep the last contact force without dropping the endpoint');
frameBatchedInk=wasBatched;send=sendBeforeAndroid;busy=busyBeforeAndroid;
draw();
const previousPaper=state.pdf_paper;
for (const [width,height] of [[600,1000],[1000,600]]) {
  state.pdf_paper={x:0,y:0,width,height};
  $('zoomPageFit').click();
  let rect=$('paperWrap').getBoundingClientRect(), size=pageViewportSpace();
  check(rect.width<=size.width+1&&rect.height<=size.height+1
    &&Math.min(Math.abs(rect.width-size.width),Math.abs(rect.height-size.height))<=1,'Fit must show the whole page');
  $('zoomPageFill').click();
  rect=$('paperWrap').getBoundingClientRect();size=pageViewportSpace();
  check(rect.width>=size.width-1&&rect.height>=size.height-1
    &&Math.min(Math.abs(rect.width-size.width),Math.abs(rect.height-size.height))<=1,
    'Fill must cover the drawing area '+JSON.stringify({page:[width,height],paper:[rect.width,rect.height],size}));
  check($('zoomPageFill').getAttribute('aria-pressed')==='true','Fill must indicate its selection');
}
state.pdf_paper=previousPaper;
resetViewportZoom();
let sheet=document.createElement('canvas');sheet.width=1100;sheet.height=9*180+90;let g=sheet.getContext('2d');
g.fillStyle='#f7f7f2';g.fillRect(0,0,sheet.width,sheet.height);g.fillStyle='#222';g.font='24px sans-serif';g.fillText('Paper Pro / Move · Thin / Medium / Thick',20,40);
let row=0;for(let [name,tool] of Object.entries(state.tools)){
let y=70+row*180;g.fillStyle='#fff';g.fillRect(10,y,1080,170);g.fillStyle='#222';g.font='18px sans-serif';g.fillText(name,24,y+28);
for(let width=1;width<=3;width++){g.save();g.translate(195+(width-1)*290,y+30);line({tool,...nativeColor(tool,tool===18?13:tool===23?1:0),points:strokePoints(samples,tool,width)},g);g.restore()}
row++}
choose(17);$('zoom').value='fit';resize();
return JSON.stringify({success:true,controls,distinct:signatures.length,grayscale:true,native_rgba:true,width_parity:true,eraser_controls:true,eraser_pointer_path:true,shader_blending:true,pencil_tilt:true,graphite_density:true,bounded_filter_raster:true,previewErrors,previewWork,committedBrushes,frame_batching:true,sheet:sheet.toDataURL()});
}catch(error){return JSON.stringify({success:false,error:String(error),stack:error.stack})}})()
'''


def main(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    app = qt.QApplication.instance() or qt.QApplication([])
    samples = [[30, 60, .15], [85, 60, .85], [130, 110, .85], [185, 60, .4], [240, 60, .7]]
    expected = {tool: {width: stroke_points(samples, tool, width) for width in (1, 2, 3)} for tool in BRUSHES}
    results, failed = {}, []
    views = []

    def run(desktop, batched=False):
        name = 'desktop' if desktop else 'mobile-ios' if batched else 'mobile'
        view = QWebEngineView()
        view.resize(1200, 900)
        views.append(view)
        view.show()

        def checked(encoded):
            try:
                result = json.loads(encoded)
                if not result['success']:
                    raise AssertionError(result)
                image = result.pop('sheet').split(',', 1)[1]
                (output / (name + '-brushes.png')).write_bytes(base64.b64decode(image))
                view.grab().save(str(output / (name + '-controls.png')))
                results[name] = result
                view.close()
                if desktop:
                    run(False)
                elif not batched:
                    run(False, True)
                else:
                    app.quit()
            except Exception as error:
                failed.append(str(error))
                app.quit()

        def loaded(ok):
            if not ok:
                failed.append('WebEngine load failed')
                app.quit()
                return
            view.page().runJavaScript('const expectedFrameBatching=' + json.dumps(desktop or batched) + ';const expected=' + json.dumps(expected) + ';' + CHECKS, checked)

        view.loadFinished.connect(loaded)
        state = Editor(Notebook.new('Brush compatibility')).state()
        state.update(brush_colors={16: 6}, save_status='Saved')
        state['frame_batched_ink'] = batched
        state['native_pen'] = not desktop and not batched
        if desktop:
            html = editor_html(state, 'logistics-notebook://brush-probe/', console_bridge=True, desktop=True)
        else:
            html = mobile_editor_html(state, 'logistics-notebook://brush-probe/', console_bridge=True)
        view.setHtml(html)

    run(True)
    qt.QTimer.singleShot(60000, lambda: (failed.append('Probe timed out'), app.quit()))
    app.exec()
    for view in views:
        view.close()
    if failed:
        raise RuntimeError('; '.join(failed))
    (output / 'brush-checks.json').write_text(json.dumps(results, indent=2) + '\n')
    log(Severity.INFO, 'Notebook brush acceptance', 'Desktop and both mobile scheduling modes passed palettes, widths, model/preview parity, bounded-filter raster, distinct pixels, grayscale and native RGBA checks.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    main(parser.parse_args().output)
