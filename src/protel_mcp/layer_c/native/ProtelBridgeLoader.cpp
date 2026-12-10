// ProtelBridgeLoader.cpp - Unicode-safe 32-bit loader for attaching ProtelMcpBridge.dll to CLIENT99SE.exe
// Usage: ProtelBridgeLoader.exe <pid> <full_path_to_ProtelMcpBridge.dll>

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#include <cstdlib>
#include <cwchar>

int wmain(int argc, wchar_t* argv[]) {
    if (argc < 3) {
        std::fwprintf(stderr, L"Usage: ProtelBridgeLoader.exe <pid> <dll_path>\n");
        return 2;
    }
    DWORD pid = static_cast<DWORD>(std::wcstoul(argv[1], nullptr, 10));
    const wchar_t* dllPath = argv[2];
    if (pid == 0 || !dllPath || std::wcslen(dllPath) == 0) {
        std::fwprintf(stderr, L"Invalid arguments\n");
        return 2;
    }

    HANDLE hProc = OpenProcess(
        PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION | PROCESS_VM_WRITE | PROCESS_VM_READ,
        FALSE, pid);
    if (!hProc) {
        std::fwprintf(stderr, L"OpenProcess(%lu) failed: %lu\n", static_cast<unsigned long>(pid), GetLastError());
        return 1;
    }

    size_t sz = (std::wcslen(dllPath) + 1) * sizeof(wchar_t);
    LPVOID remoteMem = VirtualAllocEx(hProc, nullptr, sz, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!remoteMem) {
        std::fwprintf(stderr, L"VirtualAllocEx failed: %lu\n", GetLastError());
        CloseHandle(hProc);
        return 1;
    }

    if (!WriteProcessMemory(hProc, remoteMem, dllPath, sz, nullptr)) {
        std::fwprintf(stderr, L"WriteProcessMemory failed: %lu\n", GetLastError());
        VirtualFreeEx(hProc, remoteMem, 0, MEM_RELEASE);
        CloseHandle(hProc);
        return 1;
    }

    HMODULE hKernel = GetModuleHandleW(L"kernel32.dll");
    FARPROC pLoadLib = GetProcAddress(hKernel, "LoadLibraryW");
    HANDLE hThread = CreateRemoteThread(
        hProc, nullptr, 0, reinterpret_cast<LPTHREAD_START_ROUTINE>(pLoadLib), remoteMem, 0, nullptr);
    if (!hThread) {
        std::fwprintf(stderr, L"CreateRemoteThread failed: %lu\n", GetLastError());
        VirtualFreeEx(hProc, remoteMem, 0, MEM_RELEASE);
        CloseHandle(hProc);
        return 1;
    }

    WaitForSingleObject(hThread, 5000);
    DWORD exitCode = 0;
    GetExitCodeThread(hThread, &exitCode);
    CloseHandle(hThread);
    VirtualFreeEx(hProc, remoteMem, 0, MEM_RELEASE);
    CloseHandle(hProc);

    if (exitCode == 0) {
        std::fwprintf(stderr, L"LoadLibraryW returned NULL in target process %lu\n", static_cast<unsigned long>(pid));
        return 1;
    }
    std::wprintf(L"OK loaded ProtelMcpBridge.dll into pid=%lu handle=0x%08lX\n",
                 static_cast<unsigned long>(pid), static_cast<unsigned long>(exitCode));
    return 0;
}
