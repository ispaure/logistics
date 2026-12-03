# Documentation ownership and writing

## Choose the owning guide

The [wiki home](../../docs.md) leads to desktop, mobile, feature and developer
guides. Shared Logistics workflows live under `docs/user/`,
`docs/user_mobile/` and `docs/development/`. Feature guides use the
corresponding folders under `docs/features/<owner>/`, including `bulk_rename`.
Source-local README files and `user_docs/index.md` link to those guides.
Shared APIs belong in commonUtils' wiki. Optional external features own their
own internals.

Every folder has a same-named landing that links to each immediate child.
Every page begins with an H1 after any YAML frontmatter. The desktop and mobile
viewers use that heading as the page label. Keep link text descriptive and
check incoming anchors when changing headings.

## Write for the task

- In a first-use guide, give the prerequisites, one complete task, and what
  should be visible or saved at the end.
- In a task guide, use the labels readers see in the app. Number steps that
  must happen in order. Explain platform differences, irreversible actions
  and recovery at the point where they matter.
- In a developer guide, name the owner, describe the contract that a change
  must preserve, and link to a focused check. Identify when the result needs
  native or physical-device validation.
- Give repeated procedures one home. Keep private data, dated run narratives
  and raw output with their recorded test evidence. Keep durable limits,
  diagnostic signals and validation scope in the guide.

Use the existing reader paths and add detail where it helps a real task.
[Diátaxis guidance](https://diataxis.fr/how-to-use-diataxis/) · [Google's procedure guide](https://developers.google.com/style/procedures) · [Home Office engineering guidance](https://engineering.homeoffice.gov.uk/patterns/write-effective-documentation/)

## Mobile packaging

`mobile_build/tools.py` stages the root wiki, README and license. Settings
opens `docs/user_mobile/user_mobile.md`. Use relative links for bundled pages.
For a repository-only file, such as source or a commonUtils page, add
`?checkout` before any `#fragment`. Packaged Help can open files in a known
public Logistics revision on GitHub and shows checkout instructions for
other repository-only files. Desktop follows the relative path in the checkout.

Keep raw evidence and optional local integrations out of public links and
the Help payload. [Validation artifacts](../testing/validation-artifacts.md)

## Validation

Check the edited behavior against source or tests. Run the staged Help link
and anchor checks, and use the viewer checklist when changing navigation,
entry points or packaging. [Documentation checks](documentation-viewer-verification.md)
