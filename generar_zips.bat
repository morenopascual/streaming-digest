@echo off
chcp 65001 >nul
title Generar zips de Ac2ality Digest
echo Generando los zips de Windows y Mac con la version actual...
echo.
py -B "%~dp0app_codigo\generar_zips.py"
echo.
if errorlevel 1 (echo Ha habido un error. Revisa el mensaje de arriba.) else (start "" "%~dp0para_compartir")
pause
