"""Host setup shared by the outbound-share probes: tool environment and the staged app payload."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import shutil
import sys

from logistics_build.locations import go_bin
from mobile_build.tools import stage
from mobile_build.validation.file_sharing.evidence import write_json

ROOT = Path(__file__).resolve().parents[4]
PROBE_RESULT = 'outbound-share-result.json'


def probe_environment(work, **tool_variables):
    """Return and apply os.environ plus tool_variables, a scratch Go cache and this Python/Go on PATH."""
    environment = dict(os.environ, **tool_variables, GOCACHE=str(work / 'go-cache'),
                       LOGISTICS_DEPLOY_WORKSPACE=str(work))
    environment['PATH'] = os.pathsep.join((str(Path(sys.executable).parent), str(go_bin()), environment['PATH']))
    os.environ.update(environment)
    return environment


def stage_payload(work, output):
    """Stage the app sources into work/payload, recording the staged source in output/source.json."""
    payload = work / 'payload'
    write_json(output / 'source.json', stage(ROOT, payload, allow_dirty=True))
    return payload


def copy_mobile_pyproject(work):
    shutil.copyfile(ROOT / 'mobile_build/pyproject.toml', work / 'pyproject.toml')
