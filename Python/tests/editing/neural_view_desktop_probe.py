"""Run in a visible desktop session to verify Graph rendering with a synthetic library."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import time


def synthetic_vault(root, count):
    root.mkdir()
    (root / ".noteslibrary").touch()
    for n in range(count):
        links = (
            ""
            if n % 29 == 0
            else " ".join(
                f"[[N{i:05}]]"
                for i in ((n + 1) % count, (n * 31 + 7) % count, (n // 31) * 31)
            )
        )
        (root / f"N{n:05}.md").write_text(
            f"---\nrating: {n % 5}\n---\n# Record {n}\n{links}\n#group/g{n % 23}\n"
        )
    (root / "Isolated.md").write_text("Standalone")
    (root / "Map.png").write_bytes(b"PNG")


def memory_kib():
    values = {}
    for line in subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,rss="], text=True
    ).splitlines():
        process, parent, rss = map(int, line.split())
        values[process] = (parent, rss)

    def tree(pid):
        return values[pid][1] + sum(
            tree(child) for child, (parent, _) in values.items() if parent == pid
        )

    return tree(os.getpid())


def index_only(args, scratch):
    from resource import RUSAGE_SELF, getrusage
    from statistics import median
    from unittest.mock import patch
    from commonUtils.runtime.resources.local import LocalFiles
    from features.notes_library.links.catalog import Catalog
    from features.notes_library.core.library import NotesLibrary

    os.environ["COMMONUTILS_STORAGE_ROOT"] = str(scratch / "app-data")
    vault = scratch / "vault"
    synthetic_vault(vault, args.notes)
    library = NotesLibrary(LocalFiles(vault), index_database=scratch / "names.sqlite")
    report = {"fixture_notes": args.notes + 1}
    try:
        for phase in ("cold", "warm"):
            begin = time.monotonic()
            with patch.object(library, "read", wraps=library.read) as read:
                catalog = Catalog(library, lambda *a, **kw: True).scan(lambda: False)
            report[phase + "_seconds"] = time.monotonic() - begin
            report[phase + "_body_reads"] = read.call_count
        report["links"] = sum(len(r["links"]) for r in catalog.rows.values())
        times, reads = [], []
        for i in range(20):
            path = f"N{i:05}.md"
            (vault / path).write_text("[[Isolated]]")
            begin = time.monotonic()
            library.connection_index.invalidate(path)
            with patch.object(library, "read", wraps=library.read) as read:
                catalog.update([path], lambda: False)
            reads.append(read.call_count)
            times.append((time.monotonic() - begin) * 1000)
        assert reads == [1] * 20, reads
        report.update(
            edit_p50_ms=median(times),
            edit_p95_ms=sorted(times)[18],
            edit_body_reads=max(reads),
            process_peak_rss_bytes=getrusage(RUSAGE_SELF).ru_maxrss,
        )
        out = Path(args.output)
        out.mkdir(exist_ok=True, parents=True)
        (out / "report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
    finally:
        library.close()


def run(args, scratch):
    from commonUtils.runtime.resources.local import LocalFiles
    from commonUtils.ui import pyside as qt
    from features.notes_library.desktop.library_workspace import TabbedNotesLibrary
    from shiboken6 import isValid

    os.environ["COMMONUTILS_STORAGE_ROOT"] = str(scratch / "app-data")
    vault = scratch / "vault"
    synthetic_vault(vault, args.notes)
    results = Path(args.output)
    results.mkdir(exist_ok=True, parents=True)
    app = qt.QApplication.instance() or qt.QApplication([])

    def wait(check, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            qt.QCoreApplication.sendPostedEvents(None, qt.QEvent.Type.DeferredDelete)
            if check():
                return
            time.sleep(0.002)
        raise TimeoutError("Graph probe timed out.")

    owner = TabbedNotesLibrary(lambda: LocalFiles(vault), "Synthetic library")
    owner.show()
    try:
        wait(lambda: not owner.progress.busy)
        base = memory_kib()
        started = time.monotonic()
        owner.neural_view_button.click()
        wait(lambda: owner.neural_view is not None)
        page = owner.neural_view.page

        def js(source):
            out = []
            page.runJavaScript(source, lambda result: out.append(result))
            wait(lambda: bool(out), 4)
            return out[0]

        def diagnostics():
            raw = js("JSON.stringify(window.neuralView?.diagnostics())")
            return json.loads(raw) if raw else {}

        wait(lambda: diagnostics().get("loadedScene"))
        wait(lambda: diagnostics().get("ticks", 0) >= 4)
        drawn = {
            layer: js("window.neuralView.coverage(" + json.dumps(layer) + ")")
            for layer in ("links", "nodes")
        }
        assert min(drawn.values()) > 100, (
            "GPU returned a blank plot layer",
            drawn,
            diagnostics(),
        )
        wait(lambda: diagnostics().get("ticks", 0) >= 180)
        assert js("document.querySelectorAll('#labels span').length") == 0
        stats = diagnostics()
        cold = time.monotonic() - started
        print(f"Graph ready: {stats['nodes']} nodes, {stats['renderer']}", flush=True)
        assert stats["nodes"] == args.notes + 1, stats
        assert stats.get("renderer") and stats["error"] == 0, stats
        assert not any(
            s in stats["renderer"].lower()
            for s in ("swiftshader", "llvmpipe", "software", "warp")
        ), stats
        report = {
            "target": "macOS Qt/WebEngine",
            "notes": args.notes + 1,
            "renderer": stats["renderer"],
            "version": stats["version"],
            "gpu_mark_pixels": drawn,
            "cold_seconds": cold,
            "rss_kib_before": base,
            "rss_kib_open": memory_kib(),
            "viewport": js("JSON.stringify([innerWidth,innerHeight,devicePixelRatio])"),
        }
        owner.grab().save(str(results / "graph-open.png"))
        js("for (let i = 0; i < 5; i++) document.getElementById('plus').click()")
        wait(lambda: js("document.querySelectorAll('#labels span').length") > 0)
        owner.grab().save(str(results / "graph-labels.png"))
        js("document.getElementById('fit').click()")
        # Use the rendered search control and verify its filtered graph.
        js(
            "document.getElementById('query').value='file:Isolated';document.getElementById('query').dispatchEvent(new Event('input'));"
        )
        wait(lambda: diagnostics().get("nodes") == 1)
        js(
            "document.getElementById('query').value='';document.getElementById('query').dispatchEvent(new Event('input'));"
        )
        wait(lambda: diagnostics().get("nodes") == args.notes + 1)
        if not args.smoke:
            js(
                "window.neuralView.measure(true);window.panFrames=0;const plot=document.querySelector('canvas');plot.focus();function interact(){"
                + "const key=panFrames%30===10?'+':panFrames%30===20?'-':panFrames%2?'ArrowLeft':'ArrowRight';"
                + "plot.dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,key}));"
                + "if(++window.panFrames<300)requestAnimationFrame(interact);}requestAnimationFrame(interact);"
            )
            wait(lambda: js("window.panFrames") >= 300, 90)
            frames = sorted(diagnostics()["frames"])
            report["frames"] = len(frames)
            for p in (50, 95, 99):
                report[f"frame_p{p}_ms"] = frames[
                    min(len(frames) - 1, round(len(frames) * p / 100))
                ]
            report["over_33_ms"] = sum(ms > 33.34 for ms in frames)
            before_edit = diagnostics()
            report["links"] = before_edit["links"]
            edit = time.monotonic()
            (vault / "N00000.md").write_text("[[Isolated]]")
            owner.library.connection_index.invalidate("N00000.md")
            wait(lambda: diagnostics().get("links") == before_edit["links"] + 1)
            report["edit_to_scene_ms"] = (time.monotonic() - edit) * 1000
        owner.document_tabs.close_tab(owner.document_tabs.current)
        wait(lambda: owner.neural_view is None)
        deadline = time.monotonic() + 1
        wait(lambda: time.monotonic() >= deadline, 3)
        report["rss_kib_closed"] = memory_kib()
        if not args.smoke:
            begin = time.monotonic()
            owner.neural_view_button.click()
            wait(lambda: owner.neural_view is not None)
            page = owner.neural_view.page
            wait(lambda: diagnostics().get("nodes") == args.notes + 1)
            report["warm_seconds"] = time.monotonic() - begin
            owner.document_tabs.close_tab(owner.document_tabs.current)
            wait(lambda: owner.neural_view is None)
        results.joinpath("report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
    finally:
        owner.close()
        wait(lambda: not isValid(owner) or not owner.isVisible(), 10)
        app.processEvents()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--notes", type=int, default=3000)
    parser.add_argument("--output", required=True)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--index-only", action="store_true")
    from logistics_build.build_retention import scratch

    with scratch() as work:
        args = parser.parse_args()
        (index_only if args.index_only else run)(args, work)
