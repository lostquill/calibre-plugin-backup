@echo off
rem Installe (ou met a jour) le module Sauvegarder dans Calibre a partir de ce dossier.
rem A lancer par double-clic, Calibre ferme. Refabrique d'abord Sauvegarder.zip a partir des sources.
setlocal
set "CAL=%ProgramFiles%\Calibre2"
if not exist "%CAL%\calibre-debug.exe" (
  echo Calibre est introuvable dans "%CAL%". Installez Calibre, puis relancez ce fichier.
  echo.
  pause
  exit /b 1
)
tasklist /FI "IMAGENAME eq calibre.exe" 2>nul | find /I "calibre.exe" >nul && (
  echo Calibre est ouvert. Fermez-le, puis relancez ce fichier.
  echo.
  pause
  exit /b 1
)
"%CAL%\calibre-debug.exe" -e "%~dp0outils\construire_zip.py" || goto :erreur
"%CAL%\calibre-customize.exe" -a "%~dp0Sauvegarder.zip" || goto :erreur
echo.
echo Module installe. Ouvrez Calibre : si le bouton Sauvegarder n'est pas dans la barre d'outils,
echo ajoutez-le par Preferences, Barres d'outils et menus, La barre d'outils principale.
echo.
pause
exit /b 0
:erreur
echo.
echo L'installation a echoue (voir le message ci-dessus).
echo.
pause
exit /b 1
