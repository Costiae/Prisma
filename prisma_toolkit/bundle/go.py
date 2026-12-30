"""Launcher for the extracted Prisma project."""
import sys

if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit("Python 3.11+ required for editing tools. Open START.html for offline review.")
    sys.dont_write_bytecode = True
    from prisma_toolkit.portable import entrypoint

    entrypoint()
