// Caelum Modkit launcher: starts the Modkit GUI (tools/modkit.py gui) with a windowed Python, in the launcher's folder.
// Where Python and the entry script are:
//   * runtime.ini beside the launcher, [runtime] pythonw= and entry= (tools/build_modkit.ps1 writes it for a
//     development build); a relative path there is relative to the launcher's folder;
//   * without runtime.ini (a release, where the launcher sits beside Caelum.exe):
//     modkit\python\pythonw.exe and modkit\tools\modkit.py.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string>

static std::wstring resolve(const std::wstring &directory, const wchar_t *path) {
    std::wstring p(path);
    bool absolute = p.size() >= 2 && (p[1] == L':' || (p[0] == L'\\' && p[1] == L'\\'));
    return absolute ? p : directory + L"\\" + p;
}

static bool exists(const std::wstring &path) {
    return GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES;
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR arguments, int) {
    wchar_t module[32768], python_value[32768], entry_value[32768];
    DWORD length = GetModuleFileNameW(nullptr, module, 32768);
    if (!length || length >= 32768) return 1;
    std::wstring directory(module, length);
    directory.resize(directory.find_last_of(L"\\/"));
    std::wstring config = directory + L"\\runtime.ini";
    GetPrivateProfileStringW(L"runtime", L"pythonw", L"modkit\\python\\pythonw.exe", python_value, 32768, config.c_str());
    GetPrivateProfileStringW(L"runtime", L"entry", L"modkit\\tools\\modkit.py", entry_value, 32768, config.c_str());
    std::wstring python = resolve(directory, python_value), entry = resolve(directory, entry_value);
    if (!exists(python) || !exists(entry)) {
        MessageBoxW(nullptr, exists(config) ?
                    L"Python or the Modkit was not found. Run tools\\build_modkit.ps1 again to configure runtime.ini." :
                    L"The modkit folder is missing or incomplete. Unpack the whole Caelum Modkit archive into Caelum's folder.",
                    L"Caelum Modkit", MB_ICONERROR);
        return 1;
    }
    std::wstring command = L"\"" + python + L"\" \"" + entry + L"\" gui ";
    command += arguments;
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW, nullptr,
                        directory.c_str(), &startup, &process)) {
        MessageBoxW(nullptr, L"Could not start the Modkit GUI (Python failed to start).", L"Caelum Modkit", MB_ICONERROR);
        return 1;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
}
