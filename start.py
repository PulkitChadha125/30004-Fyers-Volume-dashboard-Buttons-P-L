import os
import sys


def main():
    # Ensure project root on path
    root = os.path.dirname(os.path.abspath(__file__))
    if root not in sys.path:
        sys.path.insert(0, root)

    # When packaged with PyInstaller, use bundled assets
    if hasattr(sys, '_MEIPASS'):
        os.chdir(root)

    import uvicorn

    # Import ASGI app
    from web.server import app  # noqa: F401

    uvicorn.run("web.server:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()


