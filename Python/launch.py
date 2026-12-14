"""Entry script the project launchers run (launch_config.ini: ``launch_file = launch``).

The desktop startup sequence lives in ``desktop/shell/startup.py``; this file
stays at the top of ``Python/`` because the launchers run it as a script from
there, and the optional Ally Tools launcher imports ``launch.main``.
"""

from desktop.shell.startup import main


if __name__ == "__main__":
    raise SystemExit(main())
