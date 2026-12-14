# Developing Logistics

Start with [developer setup](setup/setup.md) and run the
[first-run walkthrough](setup/getting-started.md). It opens and saves a local
document using the checkout and its pinned desktop environment.

| I need to… | Go to |
| --- | --- |
| Understand how the app fits together | [Application architecture](architecture/architecture.md) |
| Place an editor's buttons and extra control rows | [Editor control placement](architecture/editor-controls.md) |
| Find the owner of a screen, action or feature | [Screen index](architecture/screens.md), [screen and panel ownership](architecture/ui-architecture.md), [feature guides](../features/features.md), or `python3 dev.py owners` |
| Pick and run checks for a change | [Testing Logistics](testing/testing.md) |
| Prepare a build, verify on a device or coordinate a release | [Build and release](build-release/build-release.md) |
| Update Help or its offline copy | [Maintaining the documentation](documentation/documentation.md) |

## Make your first contribution

For a fix, reproduce what the user sees with a small file or fixture. For a
new workflow, identify the result that should change. Use the owning guide to
trace the action to the code and find focused coverage. Then repeat the
workflow and run those checks. Update the affected guide when the workflow
or contract changes.

Use `python3 dev.py --help` for contributor commands and
`python3 dev.py doctor` to inspect the local environments. On Windows, use
`py` in place of `python3`.
