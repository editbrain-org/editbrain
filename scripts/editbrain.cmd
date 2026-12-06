@echo off
rem Start editbrain on Windows: scripts/launch.py with .venv's Python (see it for the options).
"%~dp0..\.venv\Scripts\python.exe" "%~dp0launch.py" %*
