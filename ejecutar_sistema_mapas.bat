@echo off
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>&1
if %errorlevel%==0 (
  py -3 sistema_mapas_seguro.py
  if %errorlevel%==0 goto :fin
)

if exist "%LocalAppData%\Programs\Python\Python311\python.exe" (
  "%LocalAppData%\Programs\Python\Python311\python.exe" sistema_mapas_seguro.py
  if %errorlevel%==0 goto :fin
)

if exist "%LocalAppData%\Programs\Python\Python312\python.exe" (
  "%LocalAppData%\Programs\Python\Python312\python.exe" sistema_mapas_seguro.py
  if %errorlevel%==0 goto :fin
)

if exist "%LocalAppData%\Programs\Python\Python313\python.exe" (
  "%LocalAppData%\Programs\Python\Python313\python.exe" sistema_mapas_seguro.py
  if %errorlevel%==0 goto :fin
)

echo.
echo No se encontro Python instalado en las rutas habituales.
echo.
echo Solucion A - Desactivar el alias de la Tienda:
echo   Configuracion ^> Aplicaciones ^> Configuracion avanzada de aplicaciones
echo   ^> Alias de ejecucion de aplicaciones
echo   Desactivar "python.exe" y "python3.exe".
echo.
echo Solucion B - Usar la ruta completa, por ejemplo:
echo   "%LocalAppData%\Programs\Python\Python311\python.exe" sistema_mapas_seguro.py
echo.
pause
:fin
