// ProtelMcpBridge.cpp - Layer C 32-bit in-process Named Pipe bridge scaffold for Protel 99 SE.
// Build as x86 (32-bit) DLL using MSVC vcvars32.bat (see build_x86.bat).
// Note: This is the Phase-1 safe scaffold providing a Named Pipe server inside CLIENT99SE.exe.
// Wiring specific ClientApi_* / ServerFactory calls is intentionally staged incrementally.

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string>
#include <atomic>

static const char* kPipeName = "\\\\.\\pipe\\Protel99SE_MCP_Bridge";
static std::atomic<bool> g_running{false};
static HANDLE g_thread = nullptr;

static std::string HandleRequest(const std::string& req) {
    if (req.find("\"ping\"") != std::string::npos) {
        DWORD pid = GetCurrentProcessId();
        return "{\"ok\":true,\"status\":\"pong\",\"payload\":{\"pid\":" + std::to_string(pid) +
               ",\"arch\":\"x86\",\"bridge\":\"ProtelMcpBridge\"}}\n";
    }
    return "{\"ok\":false,\"status\":\"not_implemented\",\"payload\":{},\"error\":\"Command dispatch pending SDK binding\"}\n";
}

static DWORD WINAPI PipeServerThread(LPVOID) {
    while (g_running.load()) {
        HANDLE hPipe = CreateNamedPipeA(
            kPipeName,
            PIPE_ACCESS_DUPLEX,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
            1, 4096, 4096, 0, nullptr);
        if (hPipe == INVALID_HANDLE_VALUE) {
            Sleep(500);
            continue;
        }
        BOOL connected = ConnectNamedPipe(hPipe, nullptr) ? TRUE : (GetLastError() == ERROR_PIPE_CONNECTED);
        if (connected) {
            char buf[4096] = {0};
            DWORD readBytes = 0;
            if (ReadFile(hPipe, buf, sizeof(buf) - 1, &readBytes, nullptr) && readBytes > 0) {
                std::string resp = HandleRequest(std::string(buf, readBytes));
                DWORD written = 0;
                WriteFile(hPipe, resp.c_str(), static_cast<DWORD>(resp.size()), &written, nullptr);
                FlushFileBuffers(hPipe);
            }
        }
        DisconnectNamedPipe(hPipe);
        CloseHandle(hPipe);
    }
    return 0;
}

BOOL APIENTRY DllMain(HMODULE hModule, DWORD reason, LPVOID) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(hModule);
        g_running.store(true);
        g_thread = CreateThread(nullptr, 0, PipeServerThread, nullptr, 0, nullptr);
    } else if (reason == DLL_PROCESS_DETACH) {
        g_running.store(false);
        if (g_thread) {
            WaitForSingleObject(g_thread, 1000);
            CloseHandle(g_thread);
            g_thread = nullptr;
        }
    }
    return TRUE;
}
