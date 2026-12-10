@echo off
setlocal
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars32.bat"
if errorlevel 1 (
    echo [ERROR] vcvars32.bat not found. Please install VS 2022 Build Tools x86 toolchain.
    exit /b 1
)
set OUTDIR=%~dp0build
if not exist "%OUTDIR%" mkdir "%OUTDIR%"

cl /nologo /LD /O2 /EHsc /MT "%~dp0ProtelMcpBridge.cpp" /Fo:"%OUTDIR%\ProtelMcpBridge.obj" /Fe:"%OUTDIR%\ProtelMcpBridge.dll" user32.lib gdi32.lib
if errorlevel 1 exit /b 1

cl /nologo /O2 /EHsc /MT "%~dp0ProtelBridgeLoader.cpp" /Fo:"%OUTDIR%\ProtelBridgeLoader.obj" /Fe:"%OUTDIR%\ProtelBridgeLoader.exe" kernel32.lib
if errorlevel 1 exit /b 1

echo [OK] Built 32-bit DLL:    %OUTDIR%\ProtelMcpBridge.dll
echo [OK] Built 32-bit Loader: %OUTDIR%\ProtelBridgeLoader.exe
