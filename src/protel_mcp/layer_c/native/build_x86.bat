@echo off
setlocal
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars32.bat"
if errorlevel 1 (
    echo [ERROR] vcvars32.bat not found. Please install VS 2022 Build Tools x86 toolchain.
    exit /b 1
)
cl /nologo /LD /O2 /EHsc /MT "%~dp0ProtelMcpBridge.cpp" /Fe:"%~dp0ProtelMcpBridge.dll"
if errorlevel 1 exit /b 1
echo [OK] Built 32-bit DLL: %~dp0ProtelMcpBridge.dll
echo [INFO] Deployment to D:\Protel\System is manual by design. Copy ProtelMcpBridge.dll and .ins when ready.
