"""PyInstaller entry point for the headless WeavewiseServer.exe sidecar.

The native Windows shell (native-shell/) launches this process and points
its WebView2 window at http://127.0.0.1:8765. Data location follows the
usual resolution: WEAVEWISE_HOME env (set by the shell to the install
folder), else the folder containing this exe.
"""

from weavewise.server import main

if __name__ == "__main__":
    main()
