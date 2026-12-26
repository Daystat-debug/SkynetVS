// SkynetVS branded native C++17 neural worker host (`SkynetVSEngine.exe`).
// Loads target CPython `python3XX.dll` in-process and activates virtual environments
// via `__PYVENV_LAUNCHER__` so Task Manager shows `SkynetVS Neural Engine` with zero
// child `python.exe` stub processes (`stub_pid == worker_pid`).
#define NOMINMAX
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <fstream>
#include <string>
#include <vector>

namespace {

constexpr wchar_t kVersionString[] = L"SkynetVSEngine 0.9.33\n";

static std::wstring full_path_w(const std::wstring& path) {
    if (path.empty()) return {};
    DWORD needed = GetFullPathNameW(path.c_str(), 0, nullptr, nullptr);
    if (needed == 0) return path;
    std::wstring out(needed, L'\0');
    DWORD written = GetFullPathNameW(path.c_str(), needed, out.data(), nullptr);
    if (written == 0) return path;
    out.resize(written);
    return out;
}

static bool is_existing_file(const std::wstring& path) {
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

static bool is_existing_dir(const std::wstring& path) {
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0;
}

static std::wstring strip_trailing_sep(std::wstring dir) {
    while (dir.size() > 3 && (dir.back() == L'\\' || dir.back() == L'/')) {
        dir.pop_back();
    }
    return dir;
}

static std::wstring dirname_w(const std::wstring& path) {
    size_t pos = path.find_last_of(L"\\/");
    if (pos == std::wstring::npos) return {};
    if (pos == 2 && path.size() >= 3 && path[1] == L':') {
        return path.substr(0, 3);
    }
    return strip_trailing_sep(path.substr(0, pos));
}

static std::string trim_ascii(const std::string& s) {
    size_t b = 0;
    size_t e = s.size();
    while (b < e && (s[b] == ' ' || s[b] == '\t' || s[b] == '\r' || s[b] == '\n')) ++b;
    while (e > b && (s[e - 1] == ' ' || s[e - 1] == '\t' || s[e - 1] == '\r' || s[e - 1] == '\n')) --e;
    return s.substr(b, e - b);
}

static std::string lower_ascii(std::string s) {
    for (char& c : s) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return s;
}

static std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return {};
    int needed = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (needed > 0) {
        std::wstring out(static_cast<size_t>(needed), L'\0');
        int written = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s.data(), static_cast<int>(s.size()), out.data(), needed);
        if (written > 0) {
            out.resize(static_cast<size_t>(written));
            return out;
        }
    }
    int acp_needed = MultiByteToWideChar(CP_ACP, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (acp_needed <= 0) return {};
    std::wstring acp_out(static_cast<size_t>(acp_needed), L'\0');
    int acp_written = MultiByteToWideChar(CP_ACP, 0, s.data(), static_cast<int>(s.size()), acp_out.data(), acp_needed);
    if (acp_written <= 0) return {};
    acp_out.resize(static_cast<size_t>(acp_written));
    return acp_out;
}

static bool parse_pyvenv_home(const std::wstring& cfg_path, std::wstring& out_home) {
    std::ifstream in(cfg_path.c_str(), std::ios::binary);
    if (!in.is_open()) return false;
    std::string raw((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    if (raw.size() >= 3 &&
        static_cast<unsigned char>(raw[0]) == 0xEF &&
        static_cast<unsigned char>(raw[1]) == 0xBB &&
        static_cast<unsigned char>(raw[2]) == 0xBF) {
        raw.erase(0, 3);
    }
    size_t pos = 0;
    while (pos < raw.size()) {
        size_t nl = raw.find('\n', pos);
        std::string line = (nl == std::string::npos) ? raw.substr(pos) : raw.substr(pos, nl - pos);
        pos = (nl == std::string::npos) ? raw.size() : (nl + 1);
        size_t eq = line.find('=');
        if (eq == std::string::npos) continue;
        std::string key = lower_ascii(trim_ascii(line.substr(0, eq)));
        if (key != "home") continue;
        std::string val = trim_ascii(line.substr(eq + 1));
        if (val.size() >= 2 &&
            ((val.front() == '"' && val.back() == '"') || (val.front() == '\'' && val.back() == '\''))) {
            val = val.substr(1, val.size() - 2);
        }
        std::wstring wide_home = utf8_to_wide(val);
        if (wide_home.empty()) return false;
        out_home = strip_trailing_sep(full_path_w(wide_home));
        return !out_home.empty();
    }
    return false;
}

static bool parse_python3_dll_minor(const std::wstring& filename, int& out_minor) {
    std::wstring low = filename;
    for (wchar_t& ch : low) {
        if (ch >= L'A' && ch <= L'Z') ch = static_cast<wchar_t>(ch - L'A' + L'a');
    }
    constexpr wchar_t kPref[] = L"python3";
    constexpr wchar_t kSuf[] = L".dll";
    constexpr size_t kPrefLen = 7;
    constexpr size_t kSufLen = 4;
    if (low.size() <= kPrefLen + kSufLen) {
        // Strictly skips `python3.dll` (stable-ABI forwarder without `Py_Main`).
        return false;
    }
    if (low.compare(0, kPrefLen, kPref) != 0) return false;
    if (low.compare(low.size() - kSufLen, kSufLen, kSuf) != 0) return false;
    std::wstring digits = low.substr(kPrefLen, low.size() - kPrefLen - kSufLen);
    int val = 0;
    for (wchar_t ch : digits) {
        if (ch < L'0' || ch > L'9') return false;
        val = val * 10 + static_cast<int>(ch - L'0');
        if (val > 9999) return false;
    }
    out_minor = val;
    return true;
}

static std::wstring find_python3_dll(const std::wstring& base_dir) {
    std::wstring pattern = base_dir + L"\\python3*.dll";
    WIN32_FIND_DATAW fd{};
    HANDLE h = FindFirstFileW(pattern.c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return {};
    std::wstring best_name;
    int best_minor = -1;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) continue;
        std::wstring cand(fd.cFileName);
        int minor = -1;
        if (parse_python3_dll_minor(cand, minor) && minor > best_minor) {
            best_minor = minor;
            best_name = cand;
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    if (best_name.empty()) return {};
    return base_dir + L"\\" + best_name;
}

static bool valid_role(const wchar_t* role) {
    return std::wcscmp(role, L"stt") == 0 ||
           std::wcscmp(role, L"tts") == 0 ||
           std::wcscmp(role, L"core") == 0;
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    if (argc >= 2 && std::wcscmp(argv[1], L"--probe-version") == 0) {
        std::fputws(kVersionString, stdout);
        std::fflush(stdout);
        return 0;
    }

    std::wstring raw_py_exe;
    int sep_idx = -1;
    for (int i = 1; i < argc; ++i) {
        if (std::wcscmp(argv[i], L"--") == 0) {
            sep_idx = i;
            break;
        }
        if (std::wcscmp(argv[i], L"--python-exe") == 0) {
            if (i + 1 >= argc) {
                std::fwprintf(stderr, L"SkynetVSEngine: missing value for --python-exe\n");
                return 2;
            }
            raw_py_exe = argv[++i];
            continue;
        }
        if (std::wcscmp(argv[i], L"--role") == 0) {
            if (i + 1 >= argc || !valid_role(argv[i + 1])) {
                std::fwprintf(stderr, L"SkynetVSEngine: invalid --role (expected stt|tts|core)\n");
                return 2;
            }
            ++i;
            continue;
        }
        std::fwprintf(stderr, L"SkynetVSEngine: unexpected argument: %ls\n", argv[i]);
        return 2;
    }

    if (raw_py_exe.empty() || sep_idx < 0 || sep_idx + 1 >= argc) {
        std::fwprintf(
            stderr,
            L"Usage: SkynetVSEngine.exe --python-exe <python.exe> [--role stt|tts|core] -- <python_args...>\n");
        return 2;
    }

    std::wstring full_py_exe = full_path_w(raw_py_exe);
    if (!is_existing_file(full_py_exe)) {
        std::fwprintf(stderr, L"SkynetVSEngine: python executable not found: %ls\n", full_py_exe.c_str());
        return 3;
    }

    std::wstring py_dir = dirname_w(full_py_exe);
    std::wstring base_dir = py_dir;

    std::wstring cfg_cand1 = py_dir + L"\\pyvenv.cfg";
    std::wstring cfg_cand2 = full_path_w(py_dir + L"\\..\\pyvenv.cfg");
    std::wstring found_cfg;
    if (is_existing_file(cfg_cand1)) {
        found_cfg = cfg_cand1;
    } else if (is_existing_file(cfg_cand2)) {
        found_cfg = cfg_cand2;
    }

    if (!found_cfg.empty()) {
        std::wstring parsed_home;
        if (parse_pyvenv_home(found_cfg, parsed_home) && is_existing_dir(parsed_home)) {
            base_dir = parsed_home;
        }
        // Populate both Win32 and CRT environments so CPython 3.12 `getpath.py`
        // activates the venv `site-packages` even under `-I` isolated mode.
        SetEnvironmentVariableW(L"__PYVENV_LAUNCHER__", full_py_exe.c_str());
        _wputenv_s(L"__PYVENV_LAUNCHER__", full_py_exe.c_str());
    }

    std::wstring dll_path = find_python3_dll(base_dir);
    if (dll_path.empty()) {
        std::fwprintf(stderr, L"SkynetVSEngine: python3XX.dll not found in %ls\n", base_dir.c_str());
        return 4;
    }

    SetDllDirectoryW(base_dir.c_str());
    HMODULE py_dll = LoadLibraryExW(dll_path.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    DWORD load_err = py_dll ? 0 : GetLastError();
    SetDllDirectoryW(nullptr);
    if (!py_dll) {
        std::fwprintf(stderr, L"SkynetVSEngine: LoadLibraryExW failed (%lu) for %ls\n", load_err, dll_path.c_str());
        return 5;
    }

    using PyMainFn = int(__cdecl*)(int, wchar_t**);
    auto py_main = reinterpret_cast<PyMainFn>(GetProcAddress(py_dll, "Py_Main"));
    if (!py_main) {
        std::fwprintf(stderr, L"SkynetVSEngine: Py_Main not exported by %ls\n", dll_path.c_str());
        return 5;
    }

    std::vector<std::wstring> py_args;
    py_args.reserve(static_cast<size_t>(argc - sep_idx));
    py_args.push_back(full_py_exe);
    for (int i = sep_idx + 1; i < argc; ++i) {
        py_args.emplace_back(argv[i]);
    }

    std::vector<wchar_t*> py_argv;
    py_argv.reserve(py_args.size() + 1);
    for (auto& s : py_args) {
        py_argv.push_back(s.data());
    }
    py_argv.push_back(nullptr);

    return py_main(static_cast<int>(py_args.size()), py_argv.data());
}
