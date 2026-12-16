"""Start the e-ink flight tracker (see eink/app.py; --help for options).

The old LED-matrix animator in display/ and scenes/ is no longer used.
"""

from eink.app import main


if __name__ == "__main__":
    main()
