# Read-only notebook corpus validation

Use the corpus harness to verify inventory, export and desktop reader
behavior with generated notebooks. `Python/features/notebooks/tests/desktop/validation/corpus_receipts.py`
owns the report, `corpus_prepare.py` runs the rehearsal and
`corpus_calibration.py` measures PDF geometry. The command-line transport
provides synthetic TAR streams to the normal export path.

## Run the synthetic rehearsal

Use an isolated source snapshot, its own desktop environment and pinned
Build Manager. From the snapshot root, substitute a fresh run ID.

```sh
BUILD_MANAGER_DEPENDENCIES=project PYTHONDONTWRITEBYTECODE=1 \
PYTHONPATH="$PWD/Python:$PWD" .venv/bin/python \
  -m logistics_build.build_retention --scratch \
  "$PWD/.venv/bin/python" -m features.notebooks.tests.desktop.validation.corpus_prepare --conservative \
  --output "$PWD/tmp/evidence/RUN_ID/corpus-conservative"
```

Omit `--conservative` for the strict fixture-only pixel and edit/save/reopen
rehearsal. The conservative fixtures include plain and legacy/modern PDF books,
blank and hidden ink, preservation-only bytes, EPUB backing and mixed ink/image
stacking. Modern PDF fixtures use `formatVersion: 2` with `cPages`; they do not
pair a legacy version with a modern page table.

The scratch wrapper redirects application storage. Each real desktop workspace
uses scratch recovery and a disposable local copy. Originals and owner-only JSON
receipts remain in the ignored output directory; editable copies and recovery
are removed with scratch. No device or simulator is needed.

## Explicit inventory and receipt scope

`run_batch(snapshot, workspace, retrieve, inspect_editor, document_ids=...)`
processes only explicitly selected visible document IDs. The default empty
selection performs no retrieval or editor work. Unknown IDs, folder IDs and
duplicates are rejected before workspace creation. Selection is not connection
authorization: the injected callback is trusted test/caller code, and this module
does not provide a live transport adapter.

Schema 3 binds the exact ID selection and captured inventory on resume. Titles
never determine export filenames. Each real folder and visible document has one
row; unselected documents are `not_selected`. The immutable metadata inventory
also records excluded IDs, reasons, occurrences and read issues, plus unidentified
occurrences. Visible documents, folders and exclusions reconcile to the identified
inventory. Duplicate occurrences and unidentified entries remain separate counts.
Reconciliation does not prove an atomic tablet snapshot or resolve unknown IDs.

The retrieval callback takes `(stable_id, destination)` and must publish only the
requested immutable export into its UUID destination. The editor callback takes
`(source_path, sampled_pages, receipt)` and works only on a disposable copy. Use a
trusted private local workspace with one writer. Checkpoints retain retrieval,
archive/open setup and completed items; handled interrupts also retain completed
editor phases. The sample is first, middle and last page, without duplicates.

Resume requires identical inventory/selection and matching SHA-256 for every
reused export. Changed, missing or interrupted unverified files are preserved and
rejected, never silently reacquired into that manifest. Editor checks rerun on
fresh copies. Hash reuse proves the local archive identity, not remote freshness.
Schema-2 receipts are rejected without migration or rewriting. Keep historical
receipts with their original source/dependency hashes; current tests produce new
receipts in a new directory. The summary records source commits and harness hashes.

## Conservative actual-editor observations

`desktop_inspector(scratch_workspace)` opens the normal desktop resource and
`NotebookWorkspace` path. It compares page IDs with the parsed source, checks the
requested page/count, delivered stroke/image counts and scene order, verifies
usable canvas geometry, and waits for supplied backgrounds and visible images
to decode. Blank, multiple, white, hidden or off-page strokes have no invented
pixel threshold.

Successful delivery is `page_render_observed`; visual correctness remains
unverified. Preservation-only pages and unavailable visible template artwork
are `page_render_unsupported`. A locked PDF is `page_render_blocked` with
`password_required`; the harness supplies no password. The reader's explicit
unsupported backing-type gate becomes `editor_open_unsupported`, while corrupt
metadata and other errors stay failures. A failing or unsupported item does not
prevent later items from receiving a result. Source hashes are checked afterward.

Unknown documents are not edited: save/reopen stays explicitly untested.
`synthetic=True` opts into known fixture counts/pixels and edit/save/close/reopen.
The strict fixture run adds a stroke only to its disposable copy and checks
original stroke payloads and embedded PDF preservation. These checks are not
physical pointer-input or native firmware acceptance.

The mixed ink/image fixture uses the current writer and synthetic image helper.
Run `test_notebook_images.py` and `test_native_image_fixture.py` alongside the
harness to cover native anchor age, stacking, resources and byte-exact public
fixture regeneration. Use [SSH transfer qualification](ssh-transfers.md) for hardware checks of
ink, images and PDF re-export.

## PDF calibration

`calibrate()` reports model import, editor canvas payload, save and portable
export/reopen measurements for imported and newly drawn Fineliner/Highlighter
strokes. A plain control and legacy/modern PDFs cover sizes, rotation, offset
crops and PDF user units. Width and geometry expectations are independent numeric
references, with ratios to the control and declared paper-height normalization.
These are model/serialization checks, not measured browser stroke edges, optical
widths, native mobile rendering or firmware matching. See [brush calibration](brush-calibration.md)
for the existing aggregate native reference and its limits.

## Real tablet data

Keep any separately approved live run read-only and bound to an exact tablet,
source revision and stable-ID selection. Scoped before/after sidecar hashes
can detect changes during acquisition. Record exclusions and interruptions
explicitly, and inspect exports on disposable local copies. Keep personal
IDs, paths, originals and derived visuals in private storage. Share only
redacted totals and synthetic fixture identifiers.

The native save picker, pen input and hardware round trips have separate
checks in [notebook hardware acceptance](hardware-acceptance.md).
