@echo off
rem CareerSafari demo: serve on LAN so the phone can connect.
rem 1) double click, keep the window open
rem 2) look at the IPv4 line printed below, e.g. 192.168.43.7
rem 3) in the app: long press splash -> Server = http://192.168.43.7:8102/fair.html
chcp 65001 >nul
cd /d "C:\Users\Lenovo\WorkBuddy\2026-11-16-00-10-08\careersafari-fair"

echo.
echo === IPv4 of this PC (choose the one on the SAME WiFi as the phone) ===
ipconfig | findstr /c:"IPv4"
echo.
echo Phone URL:  http://^<that IPv4^>:8102/fair.html
echo If the phone cannot open it: same WiFi? PC hotspot instead? firewall?
echo.
python ent_tools\fair_server.py --host 0.0.0.0 --port 8102
pause
