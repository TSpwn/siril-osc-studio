@echo off
rem ------------------------------------------------------------------
rem  OSC Studio d un double-clic (Windows).
rem
rem  Demarre Siril sans sa fenetre (siril-cli) et lui fait lancer
rem  OSC_Studio.py, range a cote de ce fichier. La fenetre noire qui
rem  s ouvre est le journal de Siril : la fermer arrete tout.
rem ------------------------------------------------------------------
setlocal
set "ICI=%~dp0"
set "SIRIL=%ProgramFiles%\Siril\bin\siril-cli.exe"
if not exist "%SIRIL%" (
    echo Siril est introuvable ici : "%SIRIL%"
    echo Installe Siril 1.4, ou corrige le chemin dans ce fichier.
    pause
    exit /b 1
)
rem Siril lit ses commandes dans un petit fichier .ssf : on l ecrit a la volee,
rem avec le chemin du script (barres obliques : Siril les prefere).
set "RECETTE=%TEMP%\osc_studio_lancer.ssf"
> "%RECETTE%" echo requires 1.4.0
>> "%RECETTE%" echo pyscript "%ICI:\=/%OSC_Studio.py"
"%SIRIL%" -d "%USERPROFILE%" -s "%RECETTE%"
if errorlevel 1 pause
