@echo off
rem 매주 로또 당첨번호를 갱신하고 report.html / docs/index.html 을 다시 만든 뒤 GitHub Pages 에 올립니다.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
if not exist data mkdir data
echo ==== %date% %time% ==== >> data\update.log
"C:\Program Files\Python313\python.exe" lotto.py update >> data\update.log 2>&1
"C:\Program Files\Python313\python.exe" lotto.py html --no-open >> data\update.log 2>&1

rem GitHub 원격 저장소가 설정돼 있으면 변경분을 커밋하고 push
git remote get-url origin >nul 2>&1 || goto :eof
git add -A >> data\update.log 2>&1
git diff --cached --quiet && (echo 변경 없음 >> data\update.log & goto :eof)
git commit -m "주간 당첨번호 업데이트" >> data\update.log 2>&1
git push origin main >> data\update.log 2>&1
