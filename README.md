# Logistics

Browse files, read and edit documents, play media, and work with remote or
encrypted offline folders in one app. Logistics runs on Windows, macOS and
Linux. The Android and iOS development app supports a subset of these tools.

## Requirements

Desktop: macOS 14.4 or later, Windows 10 (1809 or later) or Windows 11, or Linux
with glibc 2.34 or later on x86-64 and 2.39 or later on ARM64.
[Qt 6.12 supported platforms](https://doc.qt.io/qt-6.12/supported-platforms.html)

### Build tools

- Git, with the commonUtils submodule
- Python 3.12.2, installed by the launcher
- uv 0.13.4, installed by the launcher if missing
- Build Deployment Manager, at the revision pinned in `build-manager-dependency.json`
- Xcode with the iOS Simulator SDK 27.1.x, for the mobile app (iOS 15.0 or later)
- Briefcase 0.4.5 with Toga 0.5.7, for the mobile app
- Go 1.26.9, for the mobile rclone bridge
- Android SDK, Java 17 and NDK 27.2.12479018, for Android

See [developer setup](docs/development/setup/setup.md) and the
[mobile build handbook](docs/development/build-release/mobile-handbook.md).

### Optional extras

- LibVLC distribution packages: Linux video playback ([Video Player](docs/features/video/user/user.md))
- FFmpeg on PATH: YouTube Downloader
- Supplied software and rclone credentials: the ignored `Software/` and `Credentials/rclone/` folders ([Private resource directories](docs/user/configuration.md#private-resource-directories))

## Get started

1. Download **release.zip** from [GitHub Releases](https://github.com/ispaure/logistics/releases)
   when a packaged release is available. It includes the commonUtils files
   needed to launch.
2. Extract the ZIP and open the `Logistics` folder.
3. Run the launcher for your computer.

   | Computer | Launcher |
   | --- | --- |
   | Windows | Double-click **LaunchLogistics_WIN.bat** |
   | macOS | Double-click **LaunchLogistics_MAC.command** |
   | Linux | Open a terminal in the folder and run `bash LaunchLogistics_LINUX_UV.sh` |

The first launch needs an internet connection to set up Python and the required
packages. Check the [supported systems](#requirements) first.

For a Git checkout, clone with the shared utilities and run the same launcher.

```sh
git clone --recurse-submodules https://github.com/ispaure/logistics.git
```

In an existing clone, run `git submodule update --init --recursive` to fetch
missing shared files.

## Use Logistics

- [Desktop guide](docs/user/user.md) walks through creating a note, finding it
  in File Browser and returning to it from Open documents.
- [Mobile guide](docs/user_mobile/user_mobile.md) covers Android and iOS.
  Open **Settings → Help → Mobile documentation** to read it offline.
- [Feature guides and platform availability](docs/features/features.md)
  cover readers, editors, Notes Library canvases, Kanban boards and graphs, and remote transfers.

Additional emulator tools are available on request through ispaure’s **ally-tools**.

## Contribute

Start with the [developer guide](docs/development/development.md) to run a
checkout, find the owner of a change and choose a test. Use the
[build and release guide](docs/development/build-release/build-release.md) for
installable mobile apps, device validation and distribution.

## Documentation and updates

The [documentation wiki](docs/docs.md) is also available through in-app Help.
Use **Update Logistics** on the desktop landing page to update from a published
channel. To change the channel or turn off startup checks, open
**Settings → Configuration → configFile.ini → Updates**.
[Update settings](docs/user/configuration.md#logistics-updates)

## License

Logistics is available under the [MIT License](LICENSE.md).
