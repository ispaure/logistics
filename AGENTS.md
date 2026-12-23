# Repository instructions

## Root README: optional Ally Tools acknowledgement

Keep the root `README.md`'s Ally Tools coverage limited to this single sentence:

> Additional emulator tools are available on request through ispaure’s **ally-tools**.

Preserve it during README rewrites. Do not expand it into a feature row, section,
emulator list, setup guide, dependency description or integration explanation.
Do not add links to Ally Tools' repository or documentation, including Markdown
files accessed through a local feature symlink/junction or sibling checkout.

Local files under `Python/features/emulation` belong to a separate repository;
they are not bundled Logistics documentation and may be absent in public clones
and releases. Keep Ally-specific documentation in Ally Tools. This README rule
applies to future automatic documentation updates unless the user explicitly
changes the boundary. Existing authorized launcher/integration code remains
within scope for technical maintenance.

## Navigation fallback

Keep `DestinationRail.tools_menu` and the existing `tools` (Misc) icon drawing.
They are reserved for future nested destinations even when all current features
have their own rail buttons. Do not delete this code or glyph unless the user
explicitly asks for its removal.

## Boox test-app cleanup

After testing on the user's Boox, uninstall temporary Logistics test, probe and
QA apps installed for that work. Save needed test evidence before uninstalling.
Verify that the only remaining Logistics package is the main app,
`io.github.ispaure.logisticsmobile`. Preserve that app and its data; never
uninstall it or clear its storage during cleanup. If cleanup cannot finish,
report the remaining test packages rather than silently leaving them installed.
Keep test apps only when the user explicitly requests it.

## Documentation ownership and maintenance

Read [the developer index](docs/development/development.md) before structural changes.
All substantive Logistics documentation belongs in the root `docs/` wiki.
Systemic guides use `docs/user/`, `docs/user_mobile/` and `docs/development/`.
Feature guides use `docs/features/<owner>/user/`, `user_mobile/` and `development/`;
Bulk Rename uses `docs/features/bulk_rename/`. Keep source/package README and
`user_docs/index.md` entries as short compatibility links. Update the root README
for setup or major capabilities. Shared APIs are documented in commonUtils' own
root `docs/`, rather than copied into Logistics.

`Python/features/emulation` is an ignored link into a separate repository.
When explicitly asked to document that local project, resolve the link, read its
own AGENTS.md and keep its guides and commits there. Never stage those files in
Logistics, replace the link with a directory, or include its internals in public
navigation/releases. Logistics may document only its host integration boundary.

The wiki root is `docs/docs.md`. Every nested folder has a same-named landing
(`banana/banana.md`) with explicit links to every child page. Every Markdown page
begins with an H1 after optional YAML properties; that title labels its viewer row.
Describe implemented behavior and verify consequential claims against source/tests.

Keep raw test evidence (screenshots, recordings, reports and one-off probe copies)
under the repository’s ignored `tmp/evidence/<run-id>/`. Keep throwaway scripts, notes
and logs under `tmp/scratch/`. Build Manager runs go to `tmp/build-manager/runs/`
(Manager-owned) and adapter build trees and caches to `tmp/build/`. Do not add new
top-level folders or loose files to `tmp/`; `tmp/test-results/` and `test-results/`
are older locations, still read for history and cleanup. Read historical receipts at their recorded paths. Preserve
runner, Manager history, CI upload and retention access when changing a writer.
The historical archive is local-only at `test-results/mobile-evidence/`; never add
it or the legacy `docs/development/mobile-evidence/` location to Git, release
packages or mobile offline help. Keep reusable test drivers/fixtures tracked in
their test owners, and retain concise validation scope in developer guides.
Public documentation must not link to local-only artifacts.

## Branch workflow

Use the main checkout on `alpha` for routine development. Create a separate branch only
when there is a concrete reason, such as isolating concurrent work or a risky
experiment; do not create `codex/*` branches automatically.

When `git config --get logistics.releaseWorktree` names a checkout distinct from
`git config --get logistics.developmentWorktree`, reserve that separate checkout
for release coordination and leave its branch in place. If both settings name
the main checkout, keep using `alpha` there for development. Use the owning build manager's
per-checkout workspaces and disposable test devices. Do not share virtual
environments or mutable build outputs between checkouts, and leave physical
device deployment to the release coordinator while the reservation is active.

## Build and test storage lifecycle

Use the external `build_manager` package through `logistics_build/build_project.py` and
owning mobile deployment helpers for builds and local workflow validation.
`logistics_build/build_retention.py` owns Logistics retention policy; keep reusable lease
and pruning mechanics in `build_manager/retention.py`. Do not create another
independent build/cache hierarchy to bypass this policy.

Run Manager workflows so their runs land in `tmp/build-manager/runs/`: use
`build-manager start --preset NAME`, or `build-manager run PLAN --project NAME`
without `--output`. If a Manager version requires `--output`, name a fresh folder
under `tmp/build-manager/runs/`. Never point `--output` at `tmp/evidence/`,
`tmp/test-results/` or another ad hoc folder. Keep reviewed plan files and other
ad hoc evidence in `tmp/evidence/<run-id>/`.

For one-off probes, use `logistics_build.build_retention.scratch()` or
`python -m logistics_build.build_retention --scratch COMMAND ...`; `{workspace}` in command
arguments expands to its disposable path. Save concise evidence to ignored
`tmp/evidence/<run-id>/` before the scratch context exits. Use the manager's disposable
simulator/emulator backends and their owned cleanup. If a task needs an alternate
build path or temporary device, give it an explicit cleanup lifecycle and report
any leftovers; do not leave SDK/AVD copies in global temporary storage.

Automatic retention keeps three newest provider builds plus those used within
one day, with a 1 GiB soft budget per provider. Source snapshots keep three
newest plus those used within one day, with a 4 GiB soft budget. Recipe-owned
device-build workspaces keep three newest per platform plus one day, with 3 GiB
per platform across both workspace roots.
Metadata-identified Xcode project caches keep three newest eligible entries plus
one day, with a 4 GiB budget. These groups have one-hour access protection.
Budget pressure evicts oldest eligible entries sooner. Newest entries, pins,
durable holds and active locks win.
Preserve other projects' caches and all existing personal simulators/device data.
A `.keep` file anywhere inside an owned tree pins it. Active leases protect
running work. Retention never sweeps arbitrary `/tmp` paths, existing personal
simulators, shared SDKs, credentials or unclassified test evidence. Use
`python -m logistics_build.build_retention` to preview, and `--apply` to prune expired
owned outputs. Preserve build counters, signing material and the main installed
app/data. Historical prepared artifact paths may expire unless pinned.


Rebuildable compiler caches are a separate retention group from source, signed
packages and evidence. Known snapshot/device compiler caches share a 3 GiB soft
budget, one-day age limit and one-hour grace. Workflow holds do not pin these
rebuildable caches; explicit `.keep` pins and active operation locks still do.
Adopt legacy temporary probes or QA simulators explicitly before cleaning them;
never infer ownership from a display name. Keep adoption records under the
existing build-manager private root rather than creating another cache hierarchy.

## commonUtils

- `Python/commonUtils` is the shared commonUtils library. Many projects vendor it and it names none
  of them. When you change it, keep this project, its game and every other consumer out
  of its code, comments, tests, fixtures, docs, commit messages and branch names: describe
  the behaviour instead, and keep this project's options, keys and wording here. Follow
  commonUtils' own `AGENTS.md`.
