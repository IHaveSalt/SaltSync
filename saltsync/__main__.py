import sys


def run() -> int:
    if "--check" in sys.argv:
        from saltsync.check import main
    else:
        from saltsync.app import main
    return main()


if __name__ == "__main__":
    sys.exit(run())
