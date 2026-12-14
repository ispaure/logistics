"""Integrated device check for the Neural view, its actual GPU, and a single-file edit."""

import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from commonUtils.testing.stages import TestStage
from .fixtures import capture_window

TEST_STAGE = TestStage.REGRESSION


def memory():
    if sys.platform == "ios":
        import resource

        return dict(
            app_peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        )
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return dict(app_rss_bytes=int(line.split()[1]) * 1024)
    except OSError:
        pass
    return {}


def generate(folder, count):
    # A mix of hub-and-spoke, mesh and loosely bridged neighborhoods.
    widths = (380, 295, 235, 200, 180, 150, 140, 120, 100)
    ends = []
    for width in widths:
        ends.append(min(count, (ends[-1] if ends else 0) + width))
    for i in range(count):
        group = next((n for n, end in enumerate(ends) if i < end), len(ends))
        start = ends[group - 1] if group else 0
        stop = ends[group] if group < len(ends) else count
        member, size = i - start, stop - start
        targets = [start, start + (member * 19 + 43) % size] if group % 2 else [start + member % 3]
        if member % 3 == 0:
            targets.append(start + (member + 1) % size)
        references = [f"[[Node-{target:04}]]" for target in set(targets) if target != i]
        frontmatter = ""
        if member % 61 == 0:
            bridge = "[[Home]]" if not group else f"[[Node-{ends[group - 2] if group > 1 else 0:04}]]"
            frontmatter = f'---\nrelated:\n  - "{bridge}"\n---\n'
        folder.joinpath(f"Node-{i:04}.md").write_text(frontmatter + " ".join(references) + f"\n#group/g{group}\n")


async def pinch(web, apple, zoom_expression="window.neuralView.diagnostics().camera.z"):
    """Deliver a two-contact spread and verify the production plot camera."""
    geometry = json.loads(
        await web.evaluate_javascript("""
        JSON.stringify((()=>{const r=document.querySelector('canvas').getBoundingClientRect();
          return {x:r.left+r.width/2,y:r.top+r.height/2,width:innerWidth};})())
    """)
    )
    initial_zoom = await web.evaluate_javascript(zoom_expression)
    if apple:
        # WKWebView declines pointer capture for synthetic contact IDs.
        await web.evaluate_javascript("""
          (() => {
            const c=document.querySelector('canvas'), r=c.getBoundingClientRect();
            const send=(kind,id,dx)=>c.dispatchEvent(new PointerEvent('pointer'+kind,{
                pointerType:'touch',pointerId:id,clientX:r.left+r.width/2+dx,
                clientY:r.top+r.height/2,bubbles:true,cancelable:true}));
            c.setPointerCapture=()=>{};
            try {send('down',21,-20);send('down',22,20);send('move',22,45);
                 send('up',22,45);send('up',21,-20);}
            finally {delete c.setPointerCapture;}
          })()
        """)
        source = "WKWebView DOM PointerEvents"
    else:
        from android.os import SystemClock
        from android.view import InputDevice, MotionEvent
        from java import jarray

        native = web._impl.native
        scale = native.getWidth() / geometry["width"]
        start = SystemClock.uptimeMillis()
        states = [
            (MotionEvent.ACTION_DOWN, [-20]),
            (
                MotionEvent.ACTION_POINTER_DOWN
                | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT),
                [-20, 20],
            ),
            (MotionEvent.ACTION_MOVE, [-20, 45]),
            (
                MotionEvent.ACTION_POINTER_UP
                | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT),
                [-20, 45],
            ),
            (MotionEvent.ACTION_UP, [-20]),
        ]
        for action, offsets in states:
            props = jarray(MotionEvent.PointerProperties)(len(offsets))
            coords = jarray(MotionEvent.PointerCoords)(len(offsets))
            for index, dx in enumerate(offsets):
                props[index] = MotionEvent.PointerProperties()
                props[index].id, props[index].toolType = (
                    index + 1,
                    MotionEvent.TOOL_TYPE_FINGER,
                )
                coords[index] = MotionEvent.PointerCoords()
                coords[index].x = (geometry["x"] + dx) * scale
                coords[index].y = geometry["y"] * scale
                coords[index].pressure, coords[index].size = 0.5, 1.0
            event = MotionEvent.obtain(
                start,
                SystemClock.uptimeMillis(),
                action,
                len(offsets),
                props,
                coords,
                0,
                0,
                1.0,
                1.0,
                0,
                0,
                InputDevice.SOURCE_TOUCHSCREEN,
                0,
            )
            try:
                native.dispatchTouchEvent(event)
            finally:
                event.recycle()
            await asyncio.sleep(0.05)
        source = "Android touchscreen MotionEvent"
    zoom = await web.evaluate_javascript(zoom_expression)
    assert zoom > initial_zoom * 1.2, (initial_zoom, zoom)
    return dict(source=source, before=initial_zoom, after=zoom)


async def check_neural_view(probe, owner, root, evidence):
    """Called by the joint Notes probe with an admitted, synthetic library."""
    count = 1800
    result = dict(synthetic_notes=count, before=memory())
    with TemporaryDirectory(dir=root, prefix="Graph-fixture-") as directory:
        folder = Path(directory)
        await asyncio.to_thread(generate, folder, count)
        assert await owner.open_note("Home.md")
        owner.sidebar.show_sidebar()
        start = monotonic()
        owner.neural_view_button.on_press()
        graph = owner.neural_view
        assert graph is not None and owner.host.view_current(graph.view)

        async def js(code):
            return await graph.web.evaluate_javascript(code)

        async def wait_value(code, predicate, timeout=90):
            deadline = monotonic() + timeout
            while monotonic() < deadline:
                if not graph.current():
                    raise AssertionError("Graph left the active Notes route.")
                raw = await js("JSON.stringify(" + code + ")")
                value = json.loads(raw) if raw else None
                if predicate(value):
                    return value
                await asyncio.sleep(0.04)
            raise TimeoutError("Timed out waiting for " + code[:80])

        try:
            debug = "window.neuralView?.diagnostics()"
            result["index_progress"] = await wait_value(
                debug + "?.indexProgress",
                lambda p: p and p["phase"] == "links" and p["total"] >= count and p["links"] > 0,
            )
            await capture_window(probe, evidence / "neural-view-progress.png")
            state = await wait_value(
                debug, lambda d: d and d["loadedScene"] and d["ticks"] >= 1
            )
            result.update(
                renderer=state.get("renderer"),
                version=state.get("version"),
                nodes=state["nodes"],
                links=state["links"],
                cold_ms=(monotonic() - start) * 1000,
                opened=memory(),
            )
            assert state["nodes"] >= count and (state.get("version") or "").startswith(
                "WebGL 2"
            )
            result["viewport"] = await wait_value("""(() => {
              const plot=document.querySelector('canvas').getBoundingClientRect();
              const footer=document.querySelector('footer').getBoundingClientRect();
              const fit=document.querySelector('#fit').getBoundingClientRect();
              const count=document.querySelector('#count').getBoundingClientRect();
              return {x:plot.x,y:plot.y,width:plot.width,height:plot.height,
                viewportWidth:innerWidth,viewportHeight:innerHeight,footerBottom:footer.bottom,
                rowGap:innerHeight-fit.bottom,zoomCenter:document.querySelector('#zoom').getBoundingClientRect().left +
                  document.querySelector('#zoom').getBoundingClientRect().width/2,
                rowDifference:Math.abs(fit.top+fit.height/2-count.top-count.height/2)};
            })()""", lambda v: v and v["width"] > 0 and v["height"] > 0)
            layout = result["viewport"]
            assert max(abs(layout["x"]), abs(layout["y"]),
                       abs(layout["width"] - layout["viewportWidth"]),
                       abs(layout["height"] - layout["viewportHeight"]),
                       abs(layout["footerBottom"] - layout["viewportHeight"])) < 2, layout
            assert layout["rowDifference"] < 2 and layout["rowGap"] <= 12, layout
            if layout["viewportWidth"] >= 410:
                assert abs(layout["zoomCenter"] - layout["viewportWidth"] / 2) < 3, layout
            result['filter_row'] = await wait_value("""(() => {
              const [query, nodes, options] = ['#query', '#listToggle', '#settingsToggle']
                .map(id => document.querySelector(id).getBoundingClientRect());
              const center = rect => rect.top + rect.height / 2;
              return {gap: nodes.left - query.right, matched: nodes.width === options.width &&
                nodes.height === options.height, offset: Math.abs(center(query) - center(options))};
            })()""", lambda row: row and row['gap'] >= 0 and row['matched'] and row['offset'] < 2)
            if probe._is_apple():
                from mobile.privacy.screen_privacy import native_value
                native = graph.web._impl.native
                window = native_value(native, 'window')
                frame = native.convertRect(native.bounds, toView=window)
                result["native_viewport"] = [float(frame.origin.x), float(frame.origin.y),
                    float(frame.size.width), float(frame.size.height)]
                # The Neural view draws below the Home indicator on every device.
                assert abs(float(frame.origin.y) + float(frame.size.height)
                           - float(window.bounds.size.height)) < 2, result["native_viewport"]
                from mobile.platform.ios.toolbar import vertical_edge
                from mobile.platform.ios.content_background import reduce_transparency
                controller = getattr(graph.view._impl.container, 'controller', None) if graph.view._impl.container else None
                edge = vertical_edge(controller)
                result["rail_edge"] = edge
                if edge in (1, 2) and not reduce_transparency() and not owner.sidebar.expanded:
                    # Beside a side rail the canvas reaches the display edge
                    # under a progressive native blur.
                    if edge == 1:
                        assert abs(float(frame.origin.x)) < 2, result["native_viewport"]
                    else:
                        assert abs(float(frame.origin.x) + float(frame.size.width)
                                   - float(window.bounds.size.width)) < 2, result["native_viewport"]
                    blur = getattr(graph.web, '_notebook_rail_binding', None)
                    assert blur is not None, 'No rail blur'
                    result["rail_blur"] = [float(blur[0].frame.size.width), float(blur[0].frame.size.height)]
                    assert result["rail_blur"][0] > 0, result["rail_blur"]
                app = graph.view.app
                navigation = app.native_host.adapter.navigation_for(app.native_host.state.destination)
                assert navigation.isNavigationBarHidden()
                from rubicon.objc import SEL
                for name in ('interactivePopGestureRecognizer', 'interactiveContentPopGestureRecognizer'):
                    if navigation.respondsToSelector(SEL(name)):
                        gesture = native_value(navigation, name)
                        assert gesture is None or not gesture.isEnabled(), name
            assert not owner.sidebar.open_swipe(1) and not owner.sidebar.open_swipe(-1)
            assert owner.sidebar.side is None and graph.current()
            driver = (result["renderer"] or "").lower()
            software = any(
                s in driver for s in ("swiftshader", "llvmpipe", "software", "warp")
            )
            identified = any(
                s in driver
                for s in (
                    "apple",
                    "metal",
                    "adreno",
                    "mali",
                    "powervr",
                    "nvidia",
                    "radeon",
                    "intel",
                )
            )
            accelerated_view = probe._is_apple() or bool(
                graph.web._impl.native.isHardwareAccelerated()
            )
            result["hardware_renderer_identified"] = (
                identified and accelerated_view and not software
            )
            if not probe._is_apple():
                result["android_view_hardware_accelerated"] = accelerated_view
            for layer in ("nodes", "links"):
                result[layer + "_pixels"] = await js(
                    "window.neuralView.coverage(" + json.dumps(layer) + ")"
                )
                assert result[layer + "_pixels"] > 100, result
            await wait_value(debug, lambda d: d and d["ticks"] >= 180, timeout=40)
            await capture_window(probe, evidence / "neural-view.png")
            await js("""
              document.getElementById('listToggle').click();
              const find=document.getElementById('find');
              find.value='Node-0000';find.dispatchEvent(new Event('input'));
            """)
            await wait_value("document.querySelector('#listItems button')?.textContent",
                             lambda title: title and "Node-0000" in title)
            await js("document.querySelector('#listItems button').click()")
            await wait_value("document.getElementById('open').hidden", lambda hidden: hidden is False)
            result['selection_row'] = await wait_value("""(() => {
              const open = document.getElementById('open').getBoundingClientRect();
              const zoom = document.getElementById('zoom').getBoundingClientRect();
              const center = rect => rect.top + rect.height / 2;
              return {difference: center(open) - center(zoom), wide: innerWidth > 540};
            })()""", lambda row: row and (abs(row['difference']) < 2 if row['wide'] else row['difference'] > 0))
            await js("""
              cam.x = -xy[selected * 2] * cam.z;
              cam.y = -xy[selected * 2 + 1] * cam.z;
              for (let i = 0; i < 7; i++) document.getElementById('plus').click();
            """)
            await wait_value("document.querySelectorAll('#labels span').length", lambda n: n and n > 0)
            await capture_window(probe, evidence / "neural-view-zoom.png")
            await js("send('choose', {id:null});document.getElementById('fit').click()")
            result["pinch"] = await pinch(graph.web, probe._is_apple())
            await js("""
              const plot=document.querySelector('canvas'); plot.focus();
              window.neuralView.measure(true);window.neuralViewPanFrames=0;
              function moveGraph(){
                const key = neuralViewPanFrames%30===10 ? '+' : neuralViewPanFrames%30===20 ? '-' :
                  neuralViewPanFrames%2 ? 'ArrowLeft' : 'ArrowRight';
                plot.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key}));
                if(++window.neuralViewPanFrames<180)requestAnimationFrame(moveGraph);
              }requestAnimationFrame(moveGraph);
            """)
            await wait_value("window.neuralViewPanFrames", lambda n: n == 180, timeout=50)
            perf = await wait_value(debug, lambda d: d and len(d["frames"]) >= 100)
            frames = sorted(perf["frames"])
            result.update(
                {
                    f"frame_p{p}_ms": frames[
                        min(len(frames) - 1, round(len(frames) * p / 100))
                    ]
                    for p in (50, 95, 99)
                }
            )
            result["frames"] = len(frames)
            result["over_33_ms"] = sum(ms > 33.34 for ms in frames)
            await js("window.neuralView.measure(false)")
            changed = folder / "Node-0000.md"
            begin = monotonic()
            await asyncio.to_thread(changed.write_text, "[[Home]]\n#indexed/edit")
            owner.library.connection_index.invalidate(
                changed.relative_to(root).as_posix()
            )
            await wait_value(
                debug,
                lambda d: d
                and d["lastUpdate"] > perf["lastUpdate"]
                and d["links"] < perf["links"],
            )
            result.update(
                edit_to_scene_ms=(monotonic() - begin) * 1000, updated=memory()
            )
            # Exercise a node available through the same semantic controls on touch and keyboards.
            await js(
                "document.getElementById('listToggle').click();const f=document.getElementById('find');"
                "f.value='Node-0000';f.dispatchEvent(new Event('input'));"
            )
            await wait_value(
                "document.querySelector('#listItems button')?.textContent",
                lambda s: s and "Node-0000" in s,
            )
            await js("document.querySelector('#listItems button').click()")
            await wait_value(
                "document.getElementById('open').hidden", lambda hidden: hidden is False
            )
            await js("document.getElementById('open').click()")
            deadline = monotonic() + 12
            while (
                owner.path != changed.relative_to(root).as_posix()
                and monotonic() < deadline
            ):
                await asyncio.sleep(0.05)
            assert owner.path == changed.relative_to(root).as_posix()
            assert owner.neural_view is None and graph.feed is None
            assert await owner.open_note("Home.md")
            result.update(after_close=memory(), opened_file=True)
            assert result["hardware_renderer_identified"], (
                f"Hardware renderer unconfirmed: {driver}"
            )
        finally:
            if owner.neural_view:
                owner.return_from_file_action(view=owner.neural_view.view)
            (evidence / "neural-view-metrics.json").write_text(
                json.dumps(result, indent=2)
            )
    return result
