# JARVIS core

Ben's assistant core (Python, Tkinter, psutil): records which apps and windows he uses, watches the PC's health,
keeps a learned memory, logs its own comments and his feedback, moves files with a preview and Undo, and runs a local
MCP server the JARVIS app (`showcase/tauri`) links to (`showcase/tauri/sidecar/jarvis.mjs`).

One program: the Windows build (`.github/workflows/jarvis-windows.yml`) packages this folder with PyInstaller
(`jarvis-core.spec`) into `dist/jarvis-core/`, checks it (`jarvis-core.exe --self-test out.txt`), and ships it inside
the app installer (`<app>/jarvis-core`). The app starts it hidden (`--startup`) and, the first time, asks an older
separately installed core to quit. Data lives in `%LOCALAPPDATA%\JarvisPilot` either way.

Tests (Linux, headless): `for t in test_*.py; do xvfb-run -a python3 $t; done` (also with `TZ=Asia/Jerusalem`).
