"""Shared setup for notebook QA drivers that run a committed revision inside an owned scratch workspace."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
import json
import os
from pathlib import Path
import shutil

from logistics_build.build_snapshots import materialize
from mobile_build.deployment import manager_settings
from mobile_build.tools import stage

REPO = Path(__file__).resolve().parents[3]


def manager_options(root):
    """Return the Build Manager tool settings (Xcode, Android SDK, Java, ...) for ``root``."""
    options, _ = manager_settings.settings(root / 'mobile_build')
    return options


def mobile_tool_environment(options):
    """Copy ``os.environ`` with the manager's Xcode, Android SDK and Java locations."""
    return dict(os.environ, DEVELOPER_DIR=options['tools.xcode'], ANDROID_HOME=options['tools.android_sdk'],
                ANDROID_SDK_ROOT=options['tools.android_sdk'], JAVA_HOME=options['tools.java'])


def adopt_deploy_workspace(env, work):
    """Point the owning deployment helpers, here and in child processes, at the scratch workspace."""
    env['LOGISTICS_DEPLOY_WORKSPACE'] = os.environ['LOGISTICS_DEPLOY_WORKSPACE'] = str(work)


def record_owned_workspace(output, work):
    """Record the disposable workspace path as evidence."""
    (output / 'workspace.json').write_text(json.dumps(dict(path=str(work), owned=True)))


def copy_mobile_pyproject(root, work):
    """Give the scratch workspace the mobile build project file the deployment helpers read."""
    shutil.copyfile(root / 'mobile_build/pyproject.toml', work / 'pyproject.toml')


def materialize_committed_source(root, work, output, revision):
    """Export ``revision`` into ``work/source``, record its identity and return ``(source, identity)``."""
    source = work / 'source'
    identity = materialize(root, source, revision=revision)
    (output / 'committed-source.json').write_text(json.dumps(identity, indent=2))
    return source, identity


def stage_recorded_payload(source, work, output):
    """Stage the app payload from ``source`` into ``work/payload`` and record its manifest."""
    payload = work / 'payload'
    manifest = stage(source, payload)
    (output / 'source.json').write_text(json.dumps(manifest, indent=2))
    return payload


def extract_report_artifacts(output, platform, folder_name, unexpected_name_message):
    """Move the base64 PNG/RMDOC artifacts of ``<platform>-result.json`` into ``output/folder_name``.

    The report keeps only the artifact names. Missing reports are left alone, since the
    probe may have failed before publishing one.
    """
    report_path = output / (platform + '-result.json')
    if not report_path.exists():
        return
    report = json.loads(report_path.read_text())
    artifacts = report.pop('artifacts', {})
    evidence = output / folder_name
    evidence.mkdir(exist_ok=True)
    for name, encoded in artifacts.items():
        if Path(name).name != name or Path(name).suffix not in ('.png', '.rmdoc'):
            raise ValueError(unexpected_name_message)
        (evidence / name).write_bytes(base64.b64decode(encoded, validate=True))
    report['artifact_names'] = list(artifacts)
    report_path.write_text(json.dumps(report, indent=2))
