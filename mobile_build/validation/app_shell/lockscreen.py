"""Run the real resume form on leased devices using the owning deployment helper."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from mobile_build.validation.app_shell.staged_probe import probe_argument_parser, run_staged_probe


def main():
    """Command-line entry point."""
    args = probe_argument_parser(__doc__, retain_on_failure_option=True).parse_args()
    run_staged_probe(args, bundle='io.github.ispaure.logisticsnotebookqa',
                     entry_point='tests.logisticsmobile.lockscreen_probe', result_name='lockscreen-result.json',
                     retain_on_failure=args.retain_on_failure)


if __name__ == '__main__':
    main()
