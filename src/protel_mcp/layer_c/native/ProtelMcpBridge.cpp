// ProtelMcpBridge.cpp - Layer C 32-bit in-process Named Pipe bridge for Protel 99 SE (CLIENT99SE.exe)
// Built as x86 DLL via MSVC vcvars32.bat (see build_x86.bat).
// Protocol: newline-delimited JSON over \\.\pipe\Protel99SE_MCP_Bridge

#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

static const char* kPipeName = "\\\\.\\pipe\\Protel99SE_MCP_Bridge";
static const char* kBridgeVersion = "0.2.0";

static std::atomic<bool> g_running{false};
static HANDLE g_thread = nullptr;
static HMODULE g_module = nullptr;
static DWORD g_startTick = 0;

// ---- Minimal JSON helpers (zero external deps for clean 32-bit MSVC static build) ----

static std::string JsonEscape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 16);
    for (unsigned char c : s) {
        switch (c) {
            case '"':  out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                    out += buf;
                } else {
                    out.push_back(static_cast<char>(c));
                }
        }
    }
    return out;
}

static std::string WideToUtf8(const std::wstring& ws) {
    if (ws.empty()) return "";
    int len = WideCharToMultiByte(CP_UTF8, 0, ws.c_str(), static_cast<int>(ws.size()), nullptr, 0, nullptr, nullptr);
    if (len <= 0) return "";
    std::string out(static_cast<size_t>(len), '\0');
    WideCharToMultiByte(CP_UTF8, 0, ws.c_str(), static_cast<int>(ws.size()), &out[0], len, nullptr, nullptr);
    return out;
}

static std::wstring Utf8ToWide(const std::string& s) {
    if (s.empty()) return L"";
    int len = MultiByteToWideChar(CP_UTF8, 0, s.c_str(), static_cast<int>(s.size()), nullptr, 0);
    if (len <= 0) return L"";
    std::wstring out(static_cast<size_t>(len), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.c_str(), static_cast<int>(s.size()), &out[0], len);
    return out;
}

static std::string ExtractJsonString(const std::string& json, const std::string& key) {
    std::string needle = "\"" + key + "\"";
    size_t pos = json.find(needle);
    if (pos == std::string::npos) return "";
    pos = json.find(':', pos + needle.size());
    if (pos == std::string::npos) return "";
    pos = json.find('"', pos + 1);
    if (pos == std::string::npos) return "";
    ++pos;
    std::string val;
    while (pos < json.size()) {
        char c = json[pos++];
        if (c == '\\' && pos < json.size()) {
            char next = json[pos++];
            if (next == '"' || next == '\\' || next == '/') val.push_back(next);
            else if (next == 'n') val.push_back('\n');
            else if (next == 'r') val.push_back('\r');
            else if (next == 't') val.push_back('\t');
            else val.push_back(next);
        } else if (c == '"') {
            break;
        } else {
            val.push_back(c);
        }
    }
    return val;
}

static std::string GetWindowTitleUtf8(HWND hwnd) {
    int len = GetWindowTextLengthW(hwnd);
    if (len <= 0) return "";
    std::wstring buf(static_cast<size_t>(len + 1), L'\0');
    int got = GetWindowTextW(hwnd, &buf[0], len + 1);
    buf.resize(static_cast<size_t>(got > 0 ? got : 0));
    return WideToUtf8(buf);
}

static std::string GetWindowClassUtf8(HWND hwnd) {
    wchar_t buf[128] = {0};
    int got = GetClassNameW(hwnd, buf, 128);
    return got > 0 ? WideToUtf8(std::wstring(buf, static_cast<size_t>(got))) : "";
}

// ---- Process window discovery ----

struct MainWndSearch {
    DWORD pid;
    HWND best;
    LONG bestArea;
};

static BOOL CALLBACK FindMainWndProc(HWND hwnd, LPARAM lParam) {
    auto* ctx = reinterpret_cast<MainWndSearch*>(lParam);
    DWORD wpid = 0;
    GetWindowThreadProcessId(hwnd, &wpid);
    if (wpid != ctx->pid) return TRUE;
    if (!IsWindowVisible(hwnd)) return TRUE;
    std::string cls = GetWindowClassUtf8(hwnd);
    if (cls == "TApplication") return TRUE;  // Skip Delphi hidden VCL TApplication owner window
    RECT rc{0, 0, 0, 0};
    GetWindowRect(hwnd, &rc);
    LONG w = rc.right - rc.left;
    LONG h = rc.bottom - rc.top;
    if (w < 200 || h < 150) return TRUE;
    LONG area = w * h;
    if (area > ctx->bestArea) {
        ctx->bestArea = area;
        ctx->best = hwnd;
    }
    return TRUE;
}

static HWND FindProtelMainWindow() {
    MainWndSearch ctx{GetCurrentProcessId(), nullptr, -1};
    EnumWindows(FindMainWndProc, reinterpret_cast<LPARAM>(&ctx));
    return ctx.best;
}

struct ChildDocInfo {
    HWND hwnd;
    std::string title;
    std::string cls;
};

static BOOL CALLBACK EnumChildDocsProc(HWND hwnd, LPARAM lParam) {
    auto* list = reinterpret_cast<std::vector<ChildDocInfo>*>(lParam);
    if (!IsWindowVisible(hwnd)) return TRUE;
    std::string title = GetWindowTitleUtf8(hwnd);
    if (title.empty()) return TRUE;
    std::string cls = GetWindowClassUtf8(hwnd);
    // Filter out tiny labels/buttons; keep MDI documents & editor panels
    RECT rc{0, 0, 0, 0};
    GetWindowRect(hwnd, &rc);
    if ((rc.right - rc.left) >= 120 && (rc.bottom - rc.top) >= 60) {
        list->push_back({hwnd, title, cls});
    }
    return TRUE;
}

// ---- Capture main window to 24-bit BMP ----

static bool CaptureWindowToBmp(HWND hwnd, const std::wstring& path, int& outW, int& outH, std::string& err) {
    if (!hwnd || !IsWindow(hwnd)) {
        err = "Main Protel window not found";
        return false;
    }
    RECT rc{0, 0, 0, 0};
    if (!GetWindowRect(hwnd, &rc)) {
        err = "GetWindowRect failed";
        return false;
    }
    int w = rc.right - rc.left;
    int h = rc.bottom - rc.top;
    if (w <= 0 || h <= 0) {
        err = "Window is minimized or zero-sized";
        return false;
    }

    HDC hdcScreen = GetDC(nullptr);
    HDC hdcMem = CreateCompatibleDC(hdcScreen);
    HBITMAP hBmp = CreateCompatibleBitmap(hdcScreen, w, h);
    HGDIOBJ hOld = SelectObject(hdcMem, hBmp);

    BOOL okPrint = PrintWindow(hwnd, hdcMem, 0);
    if (!okPrint) {
        BitBlt(hdcMem, 0, 0, w, h, hdcScreen, rc.left, rc.top, SRCCOPY);
    }

    BITMAPINFOHEADER bi{};
    bi.biSize = sizeof(BITMAPINFOHEADER);
    bi.biWidth = w;
    bi.biHeight = h;
    bi.biPlanes = 1;
    bi.biBitCount = 24;
    bi.biCompression = BI_RGB;

    DWORD stride = ((static_cast<DWORD>(w) * 3 + 3) & ~3u);
    DWORD imgSize = stride * static_cast<DWORD>(h);
    std::vector<BYTE> pixels(imgSize);
    GetDIBits(hdcMem, hBmp, 0, static_cast<UINT>(h), pixels.data(), reinterpret_cast<BITMAPINFO*>(&bi), DIB_RGB_COLORS);

    BITMAPFILEHEADER bfh{};
    bfh.bfType = 0x4D42;  // 'BM'
    bfh.bfOffBits = sizeof(BITMAPFILEHEADER) + sizeof(BITMAPINFOHEADER);
    bfh.bfSize = bfh.bfOffBits + imgSize;

    HANDLE hFile = CreateFileW(path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    bool saved = false;
    if (hFile != INVALID_HANDLE_VALUE) {
        DWORD written = 0;
        WriteFile(hFile, &bfh, sizeof(bfh), &written, nullptr);
        WriteFile(hFile, &bi, sizeof(bi), &written, nullptr);
        WriteFile(hFile, pixels.data(), imgSize, &written, nullptr);
        CloseHandle(hFile);
        saved = true;
    } else {
        err = "CreateFileW failed for output_path";
    }

    SelectObject(hdcMem, hOld);
    DeleteObject(hBmp);
    DeleteDC(hdcMem);
    ReleaseDC(nullptr, hdcScreen);

    outW = w;
    outH = h;
    return saved;
}

// ---- Command dispatcher ----

static std::string HandleRequest(const std::string& req) {
    std::string action = ExtractJsonString(req, "action");
    HWND mainHwnd = FindProtelMainWindow();
    std::string mainTitle = mainHwnd ? GetWindowTitleUtf8(mainHwnd) : "";

    if (action == "ping") {
        DWORD pid = GetCurrentProcessId();
        DWORD uptime = GetTickCount() - g_startTick;
        char buf[1024];
        std::snprintf(
            buf, sizeof(buf),
            "{\"ok\":true,\"status\":\"pong\",\"payload\":{\"pid\":%lu,\"arch\":\"x86\",\"bridge\":\"ProtelMcpBridge\","
            "\"version\":\"%s\",\"uptime_ms\":%lu,\"main_hwnd\":%lu,\"main_title\":\"%s\"}}\n",
            static_cast<unsigned long>(pid),
            kBridgeVersion,
            static_cast<unsigned long>(uptime),
            static_cast<unsigned long>(reinterpret_cast<uintptr_t>(mainHwnd)),
            JsonEscape(mainTitle).c_str());
        return std::string(buf);
    }

    if (action == "get_state") {
        std::vector<ChildDocInfo> children;
        if (mainHwnd) {
            EnumChildWindows(mainHwnd, EnumChildDocsProc, reinterpret_cast<LPARAM>(&children));
        }
        std::string arr = "[";
        for (size_t i = 0; i < children.size() && i < 40; ++i) {
            if (i > 0) arr += ",";
            arr += "{\"hwnd\":" + std::to_string(reinterpret_cast<uintptr_t>(children[i].hwnd)) +
                   ",\"class\":\"" + JsonEscape(children[i].cls) +
                   "\",\"title\":\"" + JsonEscape(children[i].title) + "\"}";
        }
        arr += "]";
        return "{\"ok\":true,\"status\":\"ok\",\"payload\":{\"pid\":" + std::to_string(GetCurrentProcessId()) +
               ",\"main_hwnd\":" + std::to_string(reinterpret_cast<uintptr_t>(mainHwnd)) +
               ",\"main_title\":\"" + JsonEscape(mainTitle) +
               "\",\"child_count\":" + std::to_string(children.size()) +
               ",\"children\":" + arr + "}}\n";
    }

    if (action == "list_exports") {
        HMODULE hExe = GetModuleHandleA(nullptr);
        const char* symbols[] = {
            "ClientApi_OpenDocumentEntity",
            "ClientApi_PerformSaveForDocumentEntity",
            "ClientApi_PerformBackupSaveForDocumentEntity",
            "ClientApi_ShowDocument",
            "ClientApi_SetAsCurrentDocument",
            "ClientApi_LoadDocument",
            "ClientApi_FindDocumentInstanceAlreadyOpen",
            "ClientApi_FindDocumentByNameInSameFolder",
            "ClientApi_GetDocumentEntityAbsoluteAddress",
            "ClientApi_PerformAutoZoomForDocumentEntity",
            "Client_FillComboBoxWithCommands",
            "Client_FillComboBoxWithServers",
        };
        std::string found = "[";
        int hitCount = 0;
        for (const char* sym : symbols) {
            FARPROC p = GetProcAddress(hExe, sym);
            if (p != nullptr) {
                if (hitCount > 0) found += ",";
                char hexAddr[32];
                std::snprintf(hexAddr, sizeof(hexAddr), "0x%08lX", static_cast<unsigned long>(reinterpret_cast<uintptr_t>(p)));
                found += "{\"name\":\"" + std::string(sym) + "\",\"address\":\"" + hexAddr + "\"}";
                ++hitCount;
            }
        }
        found += "]";
        return "{\"ok\":true,\"status\":\"ok\",\"payload\":{\"resolved_count\":" + std::to_string(hitCount) +
               ",\"exports\":" + found + "}}\n";
    }

    if (action == "focus_window") {
        if (!mainHwnd) {
            return "{\"ok\":false,\"status\":\"no_window\",\"payload\":{},\"error\":\"Main Protel window not found\"}\n";
        }
        ShowWindow(mainHwnd, SW_RESTORE);
        SetForegroundWindow(mainHwnd);
        return "{\"ok\":true,\"status\":\"focused\",\"payload\":{\"main_hwnd\":" +
               std::to_string(reinterpret_cast<uintptr_t>(mainHwnd)) + "}}\n";
    }

    if (action == "capture_window") {
        std::string outPathUtf8 = ExtractJsonString(req, "output_path");
        if (outPathUtf8.empty()) {
            return "{\"ok\":false,\"status\":\"invalid_params\",\"payload\":{},\"error\":\"Missing output_path\"}\n";
        }
        int w = 0, h = 0;
        std::string err;
        if (!CaptureWindowToBmp(mainHwnd, Utf8ToWide(outPathUtf8), w, h, err)) {
            return "{\"ok\":false,\"status\":\"capture_failed\",\"payload\":{},\"error\":\"" + JsonEscape(err) + "\"}\n";
        }
        return "{\"ok\":true,\"status\":\"captured\",\"payload\":{\"output_path\":\"" + JsonEscape(outPathUtf8) +
               "\",\"width\":" + std::to_string(w) + ",\"height\":" + std::to_string(h) + "}}\n";
    }

    if (action == "shutdown") {
        g_running.store(false);
        return "{\"ok\":true,\"status\":\"shutting_down\",\"payload\":{\"pid\":" +
               std::to_string(GetCurrentProcessId()) + "}}\n";
    }

    return "{\"ok\":false,\"status\":\"unknown_action\",\"payload\":{\"action\":\"" + JsonEscape(action) +
           "\"},\"error\":\"Supported actions: ping, get_state, list_exports, focus_window, capture_window, shutdown\"}\n";
}

static DWORD WINAPI PipeServerThread(LPVOID) {
    while (g_running.load()) {
        HANDLE hPipe = CreateNamedPipeA(
            kPipeName,
            PIPE_ACCESS_DUPLEX,
            PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
            1, 16384, 16384, 0, nullptr);
        if (hPipe == INVALID_HANDLE_VALUE) {
            Sleep(300);
            continue;
        }
        BOOL connected = ConnectNamedPipe(hPipe, nullptr) ? TRUE : (GetLastError() == ERROR_PIPE_CONNECTED);
        if (connected) {
            char buf[8192] = {0};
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
        g_module = hModule;
        g_startTick = GetTickCount();
        DisableThreadLibraryCalls(hModule);
        g_running.store(true);
        g_thread = CreateThread(nullptr, 0, PipeServerThread, nullptr, 0, nullptr);
    } else if (reason == DLL_PROCESS_DETACH) {
        g_running.store(false);
        if (g_thread) {
            WaitForSingleObject(g_thread, 800);
            CloseHandle(g_thread);
            g_thread = nullptr;
        }
    }
    return TRUE;
}
