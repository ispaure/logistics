"""Run clipboard checks on disposable devices using the owning deployment helper."""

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
    args = probe_argument_parser(__doc__).parse_args()
    run_staged_probe(args, bundle='io.github.ispaure.logisticsclipboardqa',
                     entry_point='tests.logisticsmobile.clipboard_probe', result_name='clipboard-result.json')


if __name__ == '__main__':
    main()
