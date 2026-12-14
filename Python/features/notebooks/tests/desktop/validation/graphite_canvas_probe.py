"""Original synthetic graphite appearance and display/export boundary checks.

Optional real-browser probe. Timings are functional observations, not physical
pen latency or a benchmark conducted on an otherwise idle machine.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import traceback

from commonUtils.ui import pyside as qt
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from features.notebooks.ink.web_canvas import editor_html
from features.notebooks.ink.commands import Editor
from features.notebooks.ink.mobile.surface import mobile_editor_html
from logistics_build.build_retention import scratch
from features.notebooks.tests.desktop.graphite_fixtures import archive_members, graphite_notebook, snapshot_export
from features.notebooks.tests.desktop.webengine_driver import javascript, wait_until


CHECKS = r'''(()=>{try{
const check=(ok,message)=>{if(!ok)throw Error(message)},originalGrain=grain;
const stateBefore=JSON.stringify(state),grayBefore=$('grayscale').checked;
const cold=[];grainCache.clear();graphiteTooth.clear();
for(const mechanical of [false,true]){const start=performance.now();grain(ctx,[0,0,0],mechanical);cold.push({mechanical,ms:performance.now()-start})}
const make=(scale=1)=>{const c=document.createElement('canvas');c.width=360*scale;c.height=160*scale;
 const g=c.getContext('2d',{willReadFrequently:true});g.setTransform(scale,0,0,scale,0,0);return {c,g}};
const stroke=(tool,points,color=0)=>({tool,...nativeColor(tool,color),points});
const image=(tool,points,scale=1,color=0)=>{const {c,g}=make(scale);line(stroke(tool,points,color),g);return c};
const pixels=c=>c.getContext('2d',{willReadFrequently:true}).getImageData(0,0,c.width,c.height).data;
const digest=c=>c.toDataURL();
const compare=(a,b)=>{let sum=0,ink=0,max=0;
 for(let i=3;i<a.length;i+=4){sum+=Math.abs(a[i]-b[i]);ink+=b[i];max=Math.max(max,Math.abs(a[i]-b[i]))}
 return {normalized:sum/Math.max(1,ink),max}};
const constant=[[20,80,.5,8],[320,80,.5,8]],dense=Array.from({length:151},(_,i)=>[20+i*2,80,.5,8]);
let metrics=[];
for(const tool of [14,13]){
 const frozen=constant.map(p=>Object.freeze([...p]));Object.freeze(frozen);
 const first=image(tool,frozen),again=image(tool,frozen);
 check(digest(first)===digest(again),'Redrawing changed fixed graphite pixels '+tool);
 const sparse=pixels(first),densified=compare(pixels(image(tool,dense)),sparse);
 check(densified.normalized<.02,'History sample density changed graphite opacity '+JSON.stringify({tool,densified}));
 const retrace=compare(pixels(image(tool,[...constant,...constant.slice().reverse()])),sparse);
 check(retrace.normalized<.02,'Retracing inside one stroke darkened graphite '+JSON.stringify({tool,retrace}));
 const solid=pressure=>constant.map(([x,y,,w])=>[x,y,pressure,w]);
 const widthImage=image(tool,solid(1),8);
 const widthPixels=widthImage.getContext('2d').getImageData(240,600,1080,80).data;
 const occupiedRows=Array.from({length:80},(_,y)=>{
  const start=y*1080*4+3;
  for(let x=0;x<1080;x++)if(widthPixels[start+x*4]>16)return true;
  return false
 }).filter(Boolean).length;
 check(occupiedRows>=58&&occupiedRows<=60,
  'Graphite display width differs from its profile '+JSON.stringify({tool,occupiedRows}));
 const opacityBetween=(start,end)=>widthPixels.slice(start*1080*4,end*1080*4)
  .reduce((sum,n,i)=>i%4===3?sum+n:sum,0)/((end-start)*1080);
 const edgeContrast=opacityBetween(12,16)/opacityBetween(30,50);
 check(edgeContrast>.10&&edgeContrast<.55,
  'Firm graphite needs a lighter rim and a dark core '+JSON.stringify({tool,edgeContrast}));
 const deposition=pressure=>{
  const data=image(tool,solid(pressure),2).getContext('2d').getImageData(60,155,540,10).data;
  const alpha=data.filter((_,i)=>i%4===3);
  return {mean:alpha.reduce((sum,value)=>sum+value,0)/alpha.length,
    bare:alpha.filter(value=>value<8).length/alpha.length, dark:alpha.filter(value=>value>215).length/alpha.length};
 };
 const light=deposition(.24), half=deposition(.5), medium=deposition(tool===14?.8:.75), firm=deposition(tool===14?1:.95);
 const varied=[[20,80,.24,8],[130,80,.24,8],[200,80,.95,8],[320,80,.95,8]];
 const variedContext=image(tool,varied,2).getContext('2d');
 const average=x=>variedContext.getImageData(x,155,160,10).data.reduce((sum,n,i)=>i%4===3?sum+n:sum,0)/1600;
 check(average(460)>average(60)*3,'Graphite ignored pressure changes within one saved stroke '+tool);
 check(light.mean>17&&light.mean<39&&light.bare>.80&&light.dark>.04,
  'Light graphite should leave sparse dark flecks '+JSON.stringify({tool,light}));
 check(half.mean>light.mean&&half.mean<54&&half.bare>.33&&half.bare<.83,
  'Half-pressure graphite should be faint and broken while leaving a visible trace '+JSON.stringify({tool,half}));
 check(medium.mean>105&&medium.mean<175&&medium.bare>.04,'Medium graphite must have dark deposits and bare pores '+JSON.stringify({tool,medium}));
 check(firm.mean>medium.mean+18&&firm.bare<medium.bare,'Firm graphite failed to fill the paper tooth '+JSON.stringify({tool,medium,firm}));
 const row=image(tool,solid(.8)).getContext('2d').getImageData(30,80,272,1).data;
 let repeat8=0;for(let x=0;x<264;x++)repeat8+=Math.abs(row[x*4+3]-row[(x+8)*4+3]);
 repeat8/=264;
 check(repeat8>.5,'Graphite still has the old repeating eight-unit lattice '+tool);
 check(new Set(Array.from(row).filter((_,i)=>i%4===3)).size>3,'Graphite lost its interior paper tooth '+tool);
 let scales=[];
 for(const scale of [.5,1,2,4]){
  const one=image(tool,constant,scale),two=image(tool,constant,scale);
  check(digest(one)===digest(two),'Graphite changes across identical zoom/DPR redraws');
  scales.push({scale,width:one.width,height:one.height});
 }
 $('grayscale').checked=true;
 const gray=pixels(image(tool,solid(.8),1,7));
 check(Array.from({length:gray.length/4},(_,i)=>i*4).every(i=>!gray[i+3]||(gray[i]===gray[i+1]&&gray[i+1]===gray[i+2])),
  'Colored graphite ignores grayscale '+tool);
 $('grayscale').checked=false;
 const red=pixels(image(tool,solid(.8),1,7));
 check(Array.from({length:red.length/4},(_,i)=>i*4).some(i=>red[i+3]>100&&red[i]>red[i+1]),'Graphite lost writing hue '+tool);
 metrics.push({tool,light,half,medium,firm,densified,retrace,repeat8,occupiedRows,edgeContrast,scales});
}
const tiltPoints=strokePoints([[20,80,.7,0],[70,80,.7,.9],[120,80,.7,0]],14,3);
check(tiltPoints[1][3]>tiltPoints[0][3] && tiltPoints[2][3]===tiltPoints[0][3],
 'Pencil width did not follow the angle along one stroke');
check(digest(image(14,constant))!==digest(image(13,constant)),'Pencil and Mechanical Pencil look identical');

// Compare old and new app code with original, non-handwritten fixture paths.
const sheet=document.createElement('canvas');sheet.width=2400;sheet.height=1710;const g=sheet.getContext('2d');
g.fillStyle='#e9ece7';g.fillRect(0,0,sheet.width,sheet.height);g.fillStyle='#20251e';g.font='26px sans-serif';
const headings=['Pencil - baseline','Pencil - revised','Mechanical Pencil - baseline','Mechanical Pencil - revised'];
headings.forEach((text,i)=>g.fillText(text,i*600+20,40));
const wave=p=>Array.from({length:91},(_,i)=>[20+i*3,55+Math.sin(i/8)*18,p]);
const rows=[
 {name:'Medium width / 50%',color:0,width:2,samples:wave(.5),paper:'#fff'},
 {name:'Medium width / 75%',color:0,width:2,samples:wave(.75),paper:'#fff'},
 {name:'Medium width / 80%',color:0,width:2,samples:wave(.8),paper:'#fff'},
 {name:'Crosshatch - white paper',color:0,width:2,samples:wave(.65),paper:'#fff',hatch:true},
 {name:'Medium width / 95%',color:0,width:2,samples:wave(.95),paper:'#fff'},
 {name:'Medium width / 100%',color:0,width:2,samples:wave(1),paper:'#fff'}
];
try{
 for(let row=0;row<rows.length;row++)for(let col=0;col<4;col++){
  const spec=rows[row],tool=col<2?14:13,left=col*600,top=60+row*270;
  g.fillStyle=spec.paper;g.fillRect(left+8,top,584,256);g.fillStyle='#31382f';g.font='17px sans-serif';g.fillText(spec.name,left+20,top+26);
  grain=col%2===0?oldGraphiteGrain:originalGrain;
  g.save();g.translate(left+16,top+58);g.scale(1.8,1.8);
  line(stroke(tool,strokePoints(spec.samples,tool,spec.width),spec.color),g);
  if(spec.overlap){g.translate(0,5);line(stroke(tool,strokePoints(spec.samples,tool,spec.width),spec.color),g)}
  if(spec.hatch)for(let i=0;i<8;i++)line(stroke(tool,strokePoints([[35+i*30,15,.65],[65+i*30,100,.65]],tool,spec.width),spec.color),g);
  g.restore();
 }
}finally{grain=originalGrain}

// Native-scale live draft, pen-up compositing, and bounded work remain real.
let previewChecks=[];
setZoom(1);
const uiWarming=[];
for(const [tool,color,gray] of [[14,0,false],[14,7,false],[13,7,false],[13,7,true]]){
 $('tool').value=String(tool);$('tool').onchange();$('color').value=String(color);
 $('color').dispatchEvent(new Event('change',{bubbles:true}));
 $('grayscale').checked=gray;$('grayscale').dispatchEvent(new Event('change',{bubbles:true}));
 const create=document.createElement,upload=CanvasRenderingContext2D.prototype.putImageData;
 let canvases=0,uploads=0;
 document.createElement=function(name,...args){if(name==='canvas')canvases++;return create.call(this,name,...args)};
 CanvasRenderingContext2D.prototype.putImageData=function(...args){uploads++;return upload.apply(this,args)};
 try{
  clearDraft();points=[[30,60,.5],[50,70,.5]];inkSettings={tool,color,width:2,layer:state.layers[0][0]};preview(points);
 }finally{document.createElement=create;CanvasRenderingContext2D.prototype.putImageData=upload;points=[];clearDraft();inkSettings=null}
 check(canvases===0&&uploads===0,'Selected graphite was not warm before first contact '+JSON.stringify({tool,color,gray,canvases,uploads}));
 uiWarming.push({tool,color,gray,canvases,uploads});
}
$('grayscale').checked=false;
const oldActive=active;active=123456;
const cacheBefore=[...grainCache.keys()],masksBefore=graphiteTooth.size,oldColor=$('color').value;
$('color').value='10';$('color').dispatchEvent(new Event('change',{bubbles:true}));
active=oldActive;$('color').value=oldColor;
check(JSON.stringify([...grainCache.keys()])===JSON.stringify(cacheBefore)&&graphiteTooth.size===masksBefore,
 'UI warming did cold work during active ink');
for(const tool of [14,13]){
 const samples=wave(.65);inkSettings={tool,color:0,width:3,layer:state.layers[0][0]};
 points=[];clearDraft();ctx.clearRect(0,0,state.width,state.height);
 for(const sample of samples){points.push(sample);preview(points.slice(-2))}
 const width=Math.ceil(360*canvas.width/state.width),height=Math.ceil(160*canvas.height/state.height);
 const before=document.createElement('canvas');before.width=width;before.height=height;
 const live=before.getContext('2d');live.drawImage(canvas,0,0);live.drawImage(draft,0,0);
 const expected=document.createElement('canvas');expected.width=width;expected.height=height;
 const target=expected.getContext('2d');target.setTransform(canvas.width/state.width,0,0,canvas.height/state.height,0,0);
 line(stroke(tool,strokePoints(samples,tool,3)),target);
 const agreement=compare(pixels(before),pixels(expected));
 check(agreement.normalized<.18,'Live/completed graphite mismatch '+JSON.stringify({tool,agreement}));
 let originalGeometry=geometry,replayed=0;geometry=(...args)=>{replayed++;return originalGeometry(...args)};
 const commitStart=performance.now();try{commitDraft(tool)}finally{geometry=originalGeometry}
 const commitMs=performance.now()-commitStart,committed=document.createElement('canvas');committed.width=width;committed.height=height;
 committed.getContext('2d').drawImage(canvas,0,0);
 const after=pixels(committed),previous=pixels(before);let maxDifference=0;
 for(let i=0;i<after.length;i++)maxDifference=Math.max(maxDifference,Math.abs(after[i]-previous[i]));
 check(maxDifference<=1&&replayed===0,'Pen-up changed graphite pixels or replayed geometry '+JSON.stringify({tool,maxDifference,replayed}));
 points=Array.from({length:2000},(_,i)=>[30+i*.08,60+Math.sin(i/20)*10,.6]);clearDraft();preview(points);
 let touched=0;originalGeometry=geometry;geometry=(target,p,...args)=>{touched+=p.length;return originalGeometry(target,p,...args)};
 const moveStart=performance.now();try{points.push([190,65,.6]);preview(points.slice(-2))}finally{geometry=originalGeometry}
 const warmMoveMs=performance.now()-moveStart;
 check(touched<=4,'Graphite move reprocessed stroke history '+tool);
 previewChecks.push({tool,agreement,maxDifference,replayed,touched,commitMs,warmMoveMs});
 points=[];clearDraft();
}
if (state.pressure_stylus_only) {
 const header=document.querySelector('header');
 const controls=[header.querySelector('#notebookIdentity'),header.querySelector('.mobile-dock'),
   ...header.querySelectorAll('.notebook-header-actions button')];
 check(controls.length===5&&controls.every(button=>button.getBoundingClientRect().height>0),
   'Boox notebook header is missing controls');
 check(header.getBoundingClientRect().height<55&&controls.every(button=>Math.abs(
   button.getBoundingClientRect().top+button.getBoundingClientRect().height/2-
   header.getBoundingClientRect().top-header.getBoundingClientRect().height/2)<3),
   'Boox notebook controls occupy multiple rows');
 for (const tool of [14,13]) {
  inkSettings={tool,color:0,width:3};
  liveGraphitePressure=true;
  previewCount=0;points=[];
  ctx.clearRect(0,0,state.width,state.height);
  const samples=[[20,80,.24,0],[130,80,.24,.9],[200,80,.95,.9],[320,80,.95,0]];
  for(const sample of samples){points.push(sample);flushPreview()}
  const before=canvas.toDataURL();
  check(draftBounds===null,'Live graphite relies on a pen-up layer swap');
  ctx.clearRect(0,0,state.width,state.height);
  line(stroke(tool,strokePoints(samples,tool,3)),ctx);
  check(before===canvas.toDataURL(),'Live graphite pixels differ from replay '+tool);
  liveGraphitePressure=false;previewCount=0;points=[];
 }
}
inkSettings=null;
const warmStart=performance.now();for(let i=0;i<1000;i++)grain(ctx,[0,0,0],i%2===0);
const warm1000Ms=performance.now()-warmStart;
for(let i=0;i<80;i++)grain(ctx,[i,90,140],i%2===0);
check(grainCache.size<=24&&graphiteTooth.size<=2,'Graphite cache grows without its bounded resource budget');
$('grayscale').checked=grayBefore;
check(JSON.stringify(state)===stateBefore,'Graphite rendering mutated native stroke state');
return JSON.stringify({success:true,metrics,previewChecks,uiWarming,cold,warm1000Ms,cacheEntries:grainCache.size,toothFields:graphiteTooth.size,
 display_only:true,physical_stylus:false,sheet:sheet.toDataURL()});
}catch(error){return JSON.stringify({success:false,error:String(error),stack:error.stack})}})()'''


def main(output, baseline='HEAD'):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    old = subprocess.check_output(['git', 'show', baseline + ':Python/features/notebooks/ink/assets/drawing.js'], text=True)
    old = old[old.index('const grainCache = new Map();'):old.index('// Stored point arrays')]
    baseline_function = 'const oldGraphiteGrain=(()=>{' + old + ';return grain})();'
    app = qt.QApplication.instance() or qt.QApplication([])
    book = graphite_notebook()
    original = archive_members(book.to_bytes())
    exported = archive_members(snapshot_export(book))
    report = dict(success=False, presentations={}, baseline_revision=baseline,
                  drawing_sha256=sha256(Path('Python/features/notebooks/ink/assets/drawing.js').read_bytes()).hexdigest())
    with scratch() as workspace:
        report['workspace'] = str(workspace)
        try:
            for name, desktop, batched in [('desktop', True, True), ('mobile', False, False),
                                           ('mobile-ios', False, True), ('boox-layout', False, True)]:
                view = QWebEngineView()
                profile = QWebEngineProfile(view)  # Off-the-record; no shared disk profile.
                page = QWebEnginePage(profile, view)
                view.setPage(page)
                boox_layout = name == 'boox-layout'
                view.resize(*(990, 1260) if boox_layout else (1200, 900))
                view.show()
                try:
                    loaded = []
                    view.loadFinished.connect(loaded.append)
                    state = dict(Editor(book).state(), frame_batched_ink=batched,
                                 pressure_stylus_only=boox_layout, canvas_header=boox_layout,
                                 tablet=boox_layout)
                    html = (editor_html(state, 'logistics-notebook://graphite/', console_bridge=True, desktop=True)
                            if desktop else mobile_editor_html(state, 'logistics-notebook://graphite/', console_bridge=True))
                    view.setHtml(html)
                    wait_until(lambda: bool(loaded), 'graphite HTML load')
                    assert loaded[-1]
                    result = json.loads(javascript(view, baseline_function + CHECKS))
                    assert result['success'], result
                    (output / (name + '-before-after.png')).write_bytes(base64.b64decode(result.pop('sheet').split(',', 1)[1]))
                    report['presentations'][name] = result
                finally:
                    view.close()
                    view.deleteLater()
                    qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            assert archive_members(book.to_bytes()) == original
            assert archive_members(snapshot_export(book)) == exported
            report['native_and_export_members_unchanged'] = True
            report['success'] = True
        except Exception:
            report['error'] = traceback.format_exc()
            raise
        finally:
            (output / 'graphite-result.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--baseline', default='HEAD')
    arguments = parser.parse_args()
    main(arguments.output, arguments.baseline)
