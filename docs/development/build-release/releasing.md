# Publishing a release

[Source release](../../../.github/workflows/release.yml?checkout) publishes on pushed `v*` tags. A manual run exercises packaging without publishing. Push commonUtils first, then the Logistics commit containing its pin and reviewed release notes. A Manager release skips the commonUtils branch push when GitHub's branch already contains the pinned commit, so later shared work does not block it. Verify the published commit before tagging. Example:

```sh
git tag v1.0.0
git push origin v1.0.0
```

Open the workflow and confirm the exact published release and SHA-256-labelled `release.zip`. A manager release can select a full already-published commit without advancing development branches. See [retained publication recovery](build-manager.md#retained-source-publication-recovery). Preserve existing tags/assets. Correct binary content with a new tag.

The Full Release preset runs its selected local validation gates before tagging. The source-release workflow accepts a validation job cancellation when GitHub confirms that a hosted runner never acquired the job and no steps ran. The run records each exception and any separately declared local results in its summary and `release-hosted-validation` artifact. A test failure, timeout after assignment, or cancellation without the matching GitHub annotation blocks publication. GitHub can still display the cancelled jobs in a release run that published successfully.

Three-part versions require reviewed `.github/release-notes/` Markdown. Exact notes win, then the closest lower numbered notes in the same version/channel. Main can fall back to that version's stable notes. Missing or invalid notes stop publication.

## Testing the package locally

From the checkout root with initialized submodules:

```sh
python -m logistics_build.build_retention --scratch python "$PWD/.github/scripts/package_release.py" --root "$PWD" --output "{workspace}/release.zip"
python -m unittest discover -s .github/scripts -p 'test_*.py' -v
```

The ZIP contains tracked public source plus pinned submodules under `Logistics/`, preserves executable modes and normalizes Windows launchers to CRLF. Local dry runs read tracked working edits. CI reads the clean tag. Exclude credentials, build/cache trees, root `tmp/` and local evidence. Save needed evidence before scratch exits.

### Export a manual source snapshot

On macOS run `bash PackageSnapshot.command` from the root. It includes nonignored untracked files and current edits along with initialized submodules. Review the ZIP member list before sharing.

## In-app update channels

Use `v0.1.0-main.01`, `v1.0.0-beta.1` or `v1.0.0-alpha.1`. Legacy stable tags remain recognized. Source releases request desktop and both mobile native/runtime checks, including [iPhone, Duo and iPad](../testing/platform-checks.md#parallel-native-ios-validation), and record confirmed hosted runner exceptions. Preserve `.app-install.json` for hash-checked archive updates. Old ZIPs without it require fresh extraction. Git updates check out the release commit and pinned submodules. Older clients need an updater containing `-main.N` support or a new extraction.
