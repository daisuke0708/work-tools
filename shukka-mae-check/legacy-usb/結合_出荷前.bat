@echo off
copy /b part1.bin+part2.bin+part3.bin kensa-shukka.img
echo.
echo done (MD5=a343bf660b3895a3facc359aaf0cb79b)
certutil -hashfile kensa-shukka.img MD5
pause
