"""Run Logistics developer checks. Start with: python dev.py --help."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent


def environment_python(mobile=False):
    environment = ROOT / ('mobile_build/.venv' if mobile else '.venv')
    return environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def main(argv=None):
    from logistics_build.dev import development

    parser = development.build_parser(__doc__)
    args = parser.parse_args(argv)
    if args.command == 'test-structure':
        from logistics_build.suite_structure import main as structure_main
        return structure_main(['--inventory'] if args.inventory else ['--check'])
    if args.command == 'test-map':
        import json
        from logistics_build.validation_plans import inventory
        print(json.dumps(inventory(ROOT), indent=2))
        return 0
    if args.command == 'hygiene':
        from logistics_build.dev.hygiene import check
        return check(ROOT)
    if args.command == 'compatibility':
        from logistics_build.dev.compatibility import inventory
        for name, canonical, consumers in inventory(ROOT):
            print(f'{name} -> {", ".join(canonical)} ({len(consumers)} production consumers)')
        return 0
    if args.command in ('owners', 'test-owner'):
        from logistics_build.dev.ownership import owners, test_owner
        if args.command == 'owners':
            for name, entry in sorted(owners(ROOT).items()):
                print(f"{name}: {entry['guide']}")
            return 0
        return test_owner(ROOT, args.owner, sys.executable, dry_run=args.dry_run,
                          profile=args.profile, mode=args.mode, fail_fast=args.fail_fast)
    if args.command == 'toolchain':
        from logistics_build.dev.toolchain import check
        return check(ROOT)
    if args.command == 'architecture':
        from logistics_build.dev.architecture import check
        return check(ROOT)
    if args.command == 'setup':
        return development.setup(ROOT, args.suite, environment_python, dry_run=args.dry_run)
    if args.command == 'doctor':
        return development.doctor(ROOT, environment_python)
    if args.command == 'test':
        return development.run_test_command(ROOT, args, parser, environment_python)
    return development.run_lint_command(ROOT, args, parser, environment_python)


if __name__ == '__main__':
    sys.exit(main())
