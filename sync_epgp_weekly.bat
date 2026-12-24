@echo off
REM Weekly EPGP roster -> data/epgp_alts.json -> git push (Task Scheduler "Deus Vult EPGP").
REM The site (GitHub Actions) groups alts under mains with this map on its next daily run.
cd /d D:\Uwu-parcer-DEUS
set PYTHONIOENCODING=utf-8
echo ===== %date% %time% >> epgp_sync.log
REM full path: the "python" Store alias does not work from Task Scheduler (exit 9009)
set PY=C:\Users\7349~1\AppData\Local\Python\PYTHON~1.14-\python.exe
if not exist "%PY%" set PY=py
"%PY%" sync_epgp.py --push >> epgp_sync.log 2>&1
