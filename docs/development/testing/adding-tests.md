# Add and diagnose a Logistics test

Run from the checkout root with [host setup](testing.md#run-everyday-checks). Use `py`
for `python3` on Windows.

## Choose an observable behavior

Reproduce with synthetic input. Assert a visible state, saved/reopened content or
lifecycle outcome. Pair the failing input with a nearby success. Use
`python3 dev.py owners` and `python3 dev.py test-owner images --dry-run` to locate
a fixture and suite. Check selected cases with `dev.py test desktop --inventory`
or `dev.py test mobile --inventory`.

## Worked example: preserve files during image compression

Use `test_batch_continues_after_bad_image_and_preserves_unrelated_outputs`
in `Python/features/images/tests/desktop/test_image_folder_tool.py` as a model. It puts a
valid PNG, broken PNG and pre-existing WebP in a temporary directory,
invokes the folder action, then checks the converted dimensions, the
reported failure and the untouched files.

```sh
python3 dev.py test desktop --exact-file Python/features/images/tests/desktop/test_image_folder_tool.py
python3 dev.py test-structure
```

For a related regression, reuse the existing image fixture and assert the
result at the folder-action boundary. Use the focused test until you can
reproduce the failure and verify the fix. Then preview the
[Images owner selection](../../features/images/development/development.md#compression-regression-coverage)
with `python3 dev.py test-owner images --dry-run`.

For GUI cleanup use [QtTestCase](testing.md#correctness-checks-and-test-ownership).
Answer prompts without showing them: patch the dialog's `exec`, press the
button on the hidden dialog and return its `result()`. Calling the real `exec`
shows a modal on the developer's screen when tests run on a native Qt platform.
Synchronous Toga tests use `mobile_build/tests/support/app.py`'s `mobile_app()`
context or `create_app(self)`. Keep storage alive until window and loop cleanup.
Use the context inside a temporary-directory context so the app retires first.
For explicit loop ownership, use `commonUtils.testing.event_loop.close_loop()`
to drain executor work before removing files. Failed fixture cleanup retains
its root under `tmp/evidence/mobile-fixture-<run-id>/`. Reuse the support folder's
document/backend fixtures. Wait for bounded observable
milestones and preserve cancellation, dismissal and retirement assertions.

## Decide which files to update

| Change | Owner and check |
| --- | --- |
| New test file | Put a feature's test in `Python/features/<id>/tests/desktop/` or `tests/mobile/`, in the topic folder when the feature has one. Put other tests in the owning [central folder](runner-reference.md#test-folders). |
| Test in an existing root | Declare its stage and run it. Add a side-effect-free `__init__.py` for new desktop test folders; mobile folders have none. |
| Classified root or pattern | `test-structure.json` and runner discovery. Run structure plus execution. |
| Owner selection | `logistics_build/dev/ownership.json`. Preview with `dev.py test-owner OWNER --dry-run`. |
| Suite or prerequisite | `build-tests.json` and owning workflow plan. Inspect phase commands and gates. |
| Manager-selectable suite | `build-project.json` → `test_suites` and `logistics_build/manager_suites.py`. Verify applicable routing. |
| Environment policy | `test-environments.json`. Check the affected environment and acceptance. |
| Mobile source | Owning `mobile_sources.json`. Run `dev.py test desktop test_mobile_packaging.py`. |

## Extend native coverage deliberately

Update the owning native scenario and, for a new top-level case, the package's
`CASES` and ordered reporting in `__main__.py`. For rotation, add a stable ID,
setup and route to the [rotation inventory](../architecture/mobile-workspace-navigation.md#shared-native-rotation-inventory).
For embedded runtime smoke, update `EXPECTED_TESTS` in `Python/tests/mobile_runtime_smoke.py`. Only `--testbed` staging copies it, with the portable fixtures, into the payload root; the app never ships it.
Manager checks both report contracts in `logistics_build/manager_suites.py`.
Run the affected [native journey](../build-release/mobile-handbook.md). Record device
and source identity and save evidence before cleanup. On Boox, remove temporary
Logistics apps, verify only `io.github.ispaure.logisticsmobile` remains, preserve
its data and report any leftovers.

## Diagnose a missing or failing test

| Symptom | Check |
| --- | --- |
| Missing file | Suite, quoted glob or [exact path](testing.md#run-everyday-checks), then owner patterns |
| Missing cases | Stage and unittest discovery. Read the structure diagnostic for invalid declarations. |
| Missing Manager suite or cases | Platform/applicability and declared JUnit artifact, respectively |
| Group-only failure | Windows, tasks, patches and fixture retirement before storage deletion |
| Device behavior in question | Affected native scenario and report |

Report the behavior covered, checks and platform scope. Keep raw reports in
[ignored storage](validation-artifacts.md).
