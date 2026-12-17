"""Human-facing setting metadata; values and persistence belong to manager_settings."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

SECTIONS = {
    'tools': 'Tools and runtimes', 'ios': 'iOS simulators', 'android': 'Android emulator',
    'vm': 'Virtual machines', 'testflight': 'TestFlight', 'firebase': 'Firebase', 'google_play': 'Google Play',
    'auth': 'Credentials', 'signing': 'Apple signing', 'github': 'GitHub releases',
    'testing': 'Test environments (local and GitHub)',
    'app': 'App version', 'build': 'Build numbers',
}
HELP = {
    'tools.desktop_python': 'Python executable for desktop tests and tools on this computer.',
    'tools.manager_checkout': 'Reviewed local manager checkout for guest setup when its exact project pin is not published yet. Blank explicitly installs the remote pin; local sources and their real commonUtils pin are verified before transfer.',
    'tools.mobile_python': 'Python executable in the mobile build environment on this computer.',
    'tools.xcode': 'Xcode Developer directory for this run. Blank uses the selected system Xcode; it does not change that selection.',
    'tools.android_sdk': 'Android SDK directory containing platform tools, emulator and system images.',
    'tools.node': 'Existing Node executable for mobile DOM tests. Blank discovers Node on PATH; full mobile releases require a working runtime.',
    'tools.node_modules': 'Existing node_modules directory containing Playwright. No package is installed when settings are saved or checked.',
    'tools.chrome': 'Existing Chromium-compatible browser executable. Blank uses Playwright Chromium. The resolved path is captured before test caches are isolated; no browser is downloaded.',
    'tools.java': 'Java home used by Android Gradle builds. Blank inherits the environment.',
    'ios.iphone': 'Simulator model selector for the iPhone test backend. Tests use an owned disposable simulator.',
    'ios.duo': 'Simulator model selector for compact multi-window iOS coverage. Tests use an owned disposable simulator.',
    'ios.ipad': 'Simulator model selector for iPad coverage, when that run option is enabled.',
    'android.avd': 'Legacy existing AVD selector is unsupported. Leave empty; the manager creates and removes its own emulator.',
    'android.image': 'Derived from Test environments → Android API and local ABI. Install that SDK image before running; saving settings does not install it.',
    'android.model': 'Derived from Test environments → Android model; shared by local and hosted native tests.',
    'vm.fedora': 'Dedicated Fedora test machine. With an empty selector, the manager detects its owned Linux machine. Add or recover it in Manager settings → Test machines if unavailable.',
    'vm.windows': 'Dedicated Windows test machine. With an empty selector, the manager detects its owned Windows machine. Add or recover it in Manager settings → Test machines if unavailable.',
    'vm.fedora_mode': 'Use guest for the dedicated Fedora machine (recommended). container-on-ubuntu is an advanced alternative requiring a separately configured Ubuntu test host with rootless Podman.',
    'vm.fedora_container_host': 'Only for container-on-ubuntu mode: the explicitly authorized Ubuntu test VM name or UUID. Direct Fedora guest testing does not use this field.',
    'vm.windows_python_architecture': 'Select Python for the dedicated Windows VM. Full ARM64 validation needs a compatible WebEngine wheel in that VM. GitHub uses x64.',
    'vm.windows_webengine_wheel': 'Absolute guest path to the built PySide6 WebEngine wheel for local Windows ARM64 validation.',
    'vm.windows_webengine_sha256': 'Expected lowercase SHA-256 of the local Windows ARM64 WebEngine wheel.',
    'vm.windows_python_version': 'Optional exact CPython version for the dedicated Windows VM. Leave blank to use the shared Python version or the first supported ARM64 version.',
    'vm.windows_prepared_reference': 'Local JSON reference to prepared Windows tools. This is a path, not a tool download or credential.',
    'vm.shared_host': 'Reserved legacy shared-folder field. Isolated backends do not use it.',
    'vm.shared_guest': 'Reserved legacy shared-folder field. Isolated backends do not use it.',
    'vm.shutdown_after_run': 'Shut down the configured test VM after its operation. Enable only for a dedicated VM.',
    'auth.testflight_reference': 'Local App Store Connect authentication JSON file. Its contents are never entered here or synced to GitHub.',
    'auth.key_reference': 'Path to the existing App Store Connect private key. Store only its path here, never paste the key.',
    'auth.github_reference': 'GitHub account from Manager settings → Accounts; its login method comes with it. Not set tries GH_TOKEN, then the Git credential helper. Hosted workflows use repository secrets; local credentials are never copied to them.',
    'auth.github_kind': 'Choose the selected account reference mechanism. An explicit missing environment reference never falls back to another account.',
    'auth.reference_status': 'Whether the configured authentication reference file exists. This does not verify server access.',
    'signing.app_profile': 'Existing provisioning profile file for the main Apple app; must match the pinned identity.',
    'signing.inbox_profile': 'Existing provisioning profile file for the Apple inbox extension.',
    'signing.widget_profile': 'Existing App Store provisioning profile for the Apple widget extension. Manual signing requires profiles for all extensions; leave all profile references empty for automatic signing.',
    'signing.widget_actions_profile': 'Existing App Store provisioning profile for the widget actions extension. Manual signing requires profiles for all extensions; leave all profile references empty for automatic signing.',
    'signing.watch_profile': 'Existing App Store provisioning profile for the Watch companion; required with manual signing.',
    'signing.watch_widget_profile': 'Existing App Store provisioning profile for the Watch widget; required with manual signing.',
    'signing.team': 'Pinned Apple developer team from the existing device/signing configuration. Read only.',
    'testflight.app_id': 'App Store Connect application identifier. Identity is guarded and cannot be changed here.',
    'testflight.bundle_id': 'Apple application bundle identifier. Identity is guarded and cannot be changed here.',
    'testflight.enabled': 'Enable the configured external TestFlight distribution step. Upload still requires a reviewed operation.',
    'testflight.external_group': 'Existing external beta tester group to receive this build, for example Friends. This is a group name, not tester addresses.',
    'testflight.internal_group': 'Existing internal TestFlight group that also receives each build. Leave blank for external testing only.',
    'testflight.locale': 'Locale for the TestFlight testing notes, such as en-US.',
    'testflight.what_to_test': 'Tester-facing notes describing what to test in the uploaded build.',
    'testflight.poll_interval_seconds': 'Seconds between App Store processing checks; allowed range 1–60.',
    'testflight.processing_timeout_seconds': 'Maximum seconds to wait for App Store processing; allowed range 1–3600. Timing out does not undo an upload.',
    'firebase.app_id': 'Firebase Android application identifier from the Firebase project. This identifier is not an API credential.',
    'firebase.bundle_id': 'Android package identity. Guarded to preserve the existing application and its data.',
    'firebase.group': 'Existing Firebase tester group alias that receives the release.',
    'firebase.release_notes': 'Notes for Firebase testers for this distribution.',
    'google_play.package_name': 'Android package name registered in Play Console. Guarded to preserve the existing application and its data.',
    'google_play.track': 'Play testing track that receives the release: internal (up to 100 listed testers, no review), alpha or beta.',
    'google_play.release_notes': 'Notes for Google Play testers for this release. Play shows the first 500 characters.',
    'auth.google_play_reference': 'Google Cloud service account JSON key invited in Play Console with permission to release to testing tracks. Its contents are never entered here or synced to GitHub.',
    'github.repository': 'GitHub owner/repository that receives releases and workflow requests.',
    'github.token_environment': 'Name of the environment variable containing an optional GitHub token; never the token value.',
    'github.authentication': 'Local GitHub authentication mechanism. Credentials stay with the existing credential provider.',
    'github.workflow': 'Workflow filename to use for hosted validation and release work.',
    'github.credentials': 'Hosted jobs use repository secrets and variables. Local credential files are never copied to the workflow.',
    'app.version': 'Version in tracked pyproject.toml. Use Change tracked app version to intentionally edit source.',
    'build.uniqueness': 'Local allocation prevents duplicate build reservations on this machine; other machines need provider verification.',
    'build.next_ios': 'Preview of the next iOS build number. A number is reserved only when a build starts.',
    'build.next_android': 'Preview of the next Android build number. A number is reserved only when a build starts.',
}


# Product names and acronyms keep their own spelling in generated labels.
WORDS = {'python': 'Python', 'sdk': 'SDK', 'ios': 'iOS', 'iphone': 'iPhone', 'ipad': 'iPad',
         'android': 'Android', 'xcode': 'Xcode', 'java': 'Java', 'node': 'Node', 'chrome': 'Chrome'}
LABEL_OVERRIDES = {
    'ios.iphone': 'iPhone simulator', 'ios.duo': 'iPhone Duo simulator', 'ios.ipad': 'iPad simulator',
    'build.next_ios': 'Next iOS build number', 'build.next_android': 'Next Android build number',
    'build.uniqueness': 'Build number uniqueness', 'auth.reference_status': 'App Store Connect file',
    'signing.team': 'Apple developer team', 'app.version': 'App version',
    'testflight.internal_group': 'Internal tester group',
    'github.token_environment': 'Fallback GitHub token variable', 'github.authentication': 'Fallback GitHub login',
    'github.workflow': 'Workflow file', 'github.credentials': 'Hosted credentials',
    'android.avd': 'Existing AVD name (unsupported)',
    'vm.shared_host': 'Shared folder on this Mac', 'vm.shared_guest': 'Shared folder in the VM',
    'vm.shutdown_after_run': 'Shut down VM after the run',
}
# Older fallbacks: used only when no GitHub account is chosen.
LEGACY = {'android.avd', 'vm.shared_host', 'vm.shared_guest', 'github.token_environment', 'github.authentication'}


# Environment settings grouped by platform: each page holds what is changed
# together (a test machine, the version it must run and its GitHub runner).
ENVIRONMENTS = 'Environments & tools'
LAYOUT = (
    ('Tools and runtimes', 'Python', ('tools.desktop_python', 'tools.mobile_python', 'testing.python_version')),
    ('Tools and runtimes', 'Apple and Android tools', ('tools.xcode', 'tools.android_sdk', 'tools.java')),
    ('Tools and runtimes', 'Browser tests', ('tools.chrome', 'tools.node', 'tools.node_modules')),
    ('Tools and runtimes', 'Test machines', ('vm.shutdown_after_run',)),
    ('Tools and runtimes', 'Manager', ('tools.manager_checkout',)),
    ('macOS', 'Status', ('host.local.macos', 'host.hosted.macos')),
    ('macOS', 'This computer', ('testing.macos_local_major',)),
    ('macOS', 'GitHub-hosted', ('testing.macos_major', 'testing.macos_runner')),
    ('Windows', 'Status', ('host.local.windows', 'host.hosted.windows')),
    ('Windows', 'Test machine', ('vm.windows', 'testing.windows_major', 'vm.windows_python_architecture',
                                 'vm.windows_python_version', 'vm.windows_webengine_wheel',
                                 'vm.windows_webengine_sha256', 'vm.windows_prepared_reference')),
    ('Windows', 'GitHub-hosted', ('testing.windows_runner',)),
    ('Linux', 'Status', ('host.local.linux', 'host.hosted.linux')),
    ('Linux', 'Test machine', ('vm.fedora_mode', 'vm.fedora', 'testing.fedora_image', 'vm.fedora_container_host')),
    ('Linux', 'GitHub-hosted', ('testing.linux_runner',)),
    ('iOS', 'Status', ('host.local.ios', 'host.hosted.ios')),
    ('iOS', 'Simulators', ('testing.ios_sdk', 'ios.iphone', 'testing.iphone_runtime', 'ios.duo',
                           'testing.duo_runtime', 'ios.ipad', 'testing.ipad_runtime')),
    ('iOS', 'GitHub-hosted', ('testing.ios_runner',)),
    ('Android', 'Status', ('host.local.android', 'host.hosted.android')),
    ('Android', 'Emulator', ('testing.android_api', 'testing.android_model', 'testing.android_local_abi',
                             'android.image', 'android.model')),
    ('Android', 'GitHub-hosted', ('testing.android_github_abi', 'testing.android_runner')),
)
PLACEMENT = {name: (page, group, index) for index, (page, group, name) in
             enumerate((page, group, name) for page, group, names in LAYOUT for name in names)}


# Shorter labels once the page and sub-heading give the context.
PAGE_LABELS = {
    'tools.desktop_python': 'Desktop Python', 'tools.mobile_python': 'Mobile build Python',
    'testing.python_version': 'Required Python version', 'tools.node_modules': 'Node modules (Playwright)',
    'vm.shutdown_after_run': 'Shut down test VMs after each run', 'tools.manager_checkout': 'Local Manager checkout',
    'testing.macos_local_major': 'macOS version', 'testing.macos_major': 'macOS version',
    'testing.macos_runner': 'Runner label',
    'vm.windows': 'Test machine', 'testing.windows_major': 'Windows version',
    'vm.windows_python_architecture': 'Python architecture', 'vm.windows_python_version': 'Python version',
    'vm.windows_webengine_wheel': 'WebEngine wheel (ARM64, path in the VM)',
    'vm.windows_webengine_sha256': 'WebEngine wheel SHA-256', 'vm.windows_prepared_reference': 'Prepared tools reference',
    'testing.windows_runner': 'Runner label (x64)',
    'vm.fedora_mode': 'How Fedora runs', 'vm.fedora': 'Test machine', 'testing.fedora_image': 'Fedora version',
    'vm.fedora_container_host': 'Ubuntu container host', 'testing.linux_runner': 'Runner label (container host)',
    'testing.ios_sdk': 'Simulator SDK series', 'ios.iphone': 'iPhone simulator', 'testing.iphone_runtime': 'iPhone runtime',
    'ios.duo': 'iPhone Duo simulator', 'testing.duo_runtime': 'iPhone Duo runtime', 'ios.ipad': 'iPad simulator',
    'testing.ipad_runtime': 'iPad runtime', 'testing.ios_runner': 'Runner label',
    'testing.android_api': 'API level', 'testing.android_model': 'Device profile',
    'testing.android_local_abi': 'Emulator ABI', 'android.image': 'System image (from API level and ABI)',
    'android.model': 'Emulator model (from device profile)', 'testing.android_github_abi': 'Emulator ABI',
    'testing.android_runner': 'Runner label',
}
SIMULATORS = {'ios.iphone': 'iPhone', 'ios.duo': 'iPhone Duo', 'ios.ipad': 'iPad'}


def place(name, entry):
    if name in PLACEMENT:
        page, group, index = PLACEMENT[name]
        entry.update(page=[ENVIRONMENTS, page], group=group, order=index)
    if name in PAGE_LABELS:
        entry['label'] = PAGE_LABELS[name]
    if name.startswith('host.'):
        entry['label'] = 'This computer' if name.startswith('host.local.') else 'GitHub-hosted'
    if name in SIMULATORS:
        # Blank is the normal case: any available simulator of this kind is copied for each run.
        entry['placeholder'] = 'Automatic · any available ' + SIMULATORS[name] + ' simulator'
        entry['description'] = ('Blank uses any available ' + SIMULATORS[name] + ' simulator on the runtime below. '
                                'Enter a simulator name or UDID to always start from that one. '
                                'Each run works on a disposable copy.')
    if name in ('build.next_ios', 'build.next_android'):
        # A per-run preview: shown next to the build number override in Choose work.
        entry.update(display='run', label='iOS' if name.endswith('ios') else 'Android',
                     description='Next ' + ('iOS' if name.endswith('ios') else 'Android') + ' build number. '
                                 'Reserved only when a build starts; local reservations are locked, '
                                 'other machines need provider verification.')
    if name == 'build.uniqueness':
        entry['display'] = 'hidden'


def generated_label(name):
    words = name.split('.', 1)[1].replace('_', ' ').split()
    text = ' '.join(WORDS.get(word, word) for word in words)
    return text[:1].upper() + text[1:]


def describe_settings(rows):
    from logistics_build.environment_matrix import DESCRIPTIONS, LABELS
    for name, entry in rows.items():
        if name.startswith('testing.'):
            # Short: the value source line already names the tracked file and GitHub sharing.
            entry['description'] = DESCRIPTIONS[name.removeprefix('testing.')] + ' Saved in test-environments.json.'
        entry.setdefault('section', SECTIONS.get(name.split('.')[0], 'Capabilities'))
        entry.setdefault('label', LABELS.get(name.removeprefix('testing.'), generated_label(name)))
        if name in LABEL_OVERRIDES:
            entry['label'] = LABEL_OVERRIDES[name]
        if name in LEGACY:
            entry['section'] = 'Legacy'
        if name in {'testing.android_local_abi', 'testing.android_github_abi'}:
            entry['choices'] = ('arm64-v8a', 'x86_64')
        if name.startswith('testing.'):
            pass
        elif name in HELP:
            entry['description'] = HELP[name]
        elif entry.get('read_only') and entry.get('description'):
            pass
        else:
            raise ValueError('Setting needs an explicit explanation: '+name)
        if name.endswith('app_id'):
            entry['label'] = 'Application ID'
        elif name.endswith('bundle_id'):
            entry['label'] = 'Bundle / package ID'
        elif name == 'testflight.poll_interval_seconds':
            entry['label'] = 'Processing check interval'
        elif name == 'testflight.processing_timeout_seconds':
            entry['label'] = 'Processing timeout'
        if name in {'testflight.what_to_test','testflight.external_group','firebase.release_notes','firebase.group',
                    'google_play.release_notes'}:
            entry['section']='Defaults for new runs'
            entry['description'] += ' Project default; a preset or run can change it in Choose work.'
        if name in ('testflight.what_to_test', 'firebase.release_notes', 'google_play.release_notes'):
            entry['kind'] = 'multiline'
        if name == 'google_play.track':
            entry['choices'] = ('internal', 'alpha', 'beta')
        if name == 'auth.github_kind':
            entry['choices'] = ('auto','credential-helper','environment-name')
        if name in ('vm.fedora', 'vm.windows'):
            entry['label'] = 'Fedora test machine' if name == 'vm.fedora' else 'Windows test machine'
            if entry.get('origin', '').startswith('Automatic selection unavailable:'):
                entry['description'] += ' ' + entry['origin']
        if name == 'vm.windows_python_architecture':
            entry['label'] = 'Windows VM Python architecture'
            entry['choices'] = ('x86_64', 'arm64')
        if name == 'vm.windows_python_version':
            entry['label'] = 'Windows VM Python version'
        if name == 'vm.windows_webengine_wheel':
            entry['label'] = 'Windows ARM64 WebEngine wheel (guest path)'
        if name == 'vm.windows_webengine_sha256':
            entry['label'] = 'Windows ARM64 WebEngine wheel SHA-256'
        if name == 'vm.fedora_mode':
            entry['label'] = 'Fedora execution mode'
            entry['choices'] = ('guest', 'container-on-ubuntu')
        if name == 'vm.fedora_container_host':
            entry['label'] = 'Ubuntu host for Fedora container (advanced)'
            entry['visible_when'] = {'vm.fedora_mode': 'container-on-ubuntu'}
        if name == 'vm.fedora':
            entry['visible_when'] = {'vm.fedora_mode': 'guest'}
        if entry.get('kind') == 'int':
            entry.update(minimum=1, maximum=60 if name.endswith('poll_interval_seconds') else 3600, suffix=' s')
        place(name, entry)
    return rows
