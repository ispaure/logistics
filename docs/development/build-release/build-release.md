# Build and release

Use the standalone Build Deployment Manager to validate supported
platforms, prepare an app or coordinate distribution. The Logistics adapter
defines the project plans and gates. Choose the artifact, device installation
or delivery operation you need. For ordinary source changes, start with
[focused tests](../testing/testing.md).

## Run a build or release

Open the [operator guide](operator/operator.md) to
[register the checkout and prepare tools](operator/setup.md), then
[choose an operation and review its source and target](operator/workflows.md).

## Understand or change the build system

Use [build and deployment ownership](build-tooling.md) when changing project
policy or platform helpers. The [validation plan walkthrough](build-manager-journeys.md#trace-a-validation-plan)
follows a reviewed plan through the adapter and its fixture tests.

## Procedure and reference guides

| Task | Guide |
| --- | --- |
| Change plan, backend or retention policy | [Build Manager adapter](build-manager.md) |
| Set up or diagnose native builds | [Mobile handbook](mobile-handbook.md), [launcher commands](mobile-launchers.md) |
| Change staged source or notices | [Mobile preparation](mobile-preparation.md), [open-source notices](open-source-notices.md) |
| Install on devices or distribute betas | [Device deployment](mobile-device-deployment.md), [TestFlight](mobile-testflight.md) |
| Publish a source release | [Release gates](releasing.md) |
| Reproduce the experimental Qt app | [iOS Qt proof](qt-proof-launchers.md) |
