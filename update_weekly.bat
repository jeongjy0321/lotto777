@echo off
rem Weekly lotto update: refresh data, rebuild report.html and docs/index.html, push to GitHub Pages.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist data mkdir data
echo ==== %date% %time% ==== >> data\update.log
"C:\Program Files\Python313\python.exe" lotto.py update >> data\update.log 2>&1
"C:\Program Files\Python313\python.exe" lotto.py html --no-open >> data\update.log 2>&1

git remote get-url origin >nul 2>&1
if errorlevel 1 goto :eof
git add -A >> data\update.log 2>&1
git diff --cached --quiet
if not errorlevel 1 (
  echo no changes >> data\update.log
  goto :eof
)
git commit -m "Weekly lotto data update" >> data\update.log 2>&1
git push origin main >> data\update.log 2>&1
echo pushed >> data\update.log
