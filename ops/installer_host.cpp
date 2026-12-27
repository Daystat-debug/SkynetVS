// SkynetVS Desktop Lab native single-file C++17 Win32 x64 installer & uninstaller stub.
// Zero external DLLs, zero Python dependency, asInvoker (no UAC), PerMonitorV2 DPI,
// bcrypt.dll SHA-256 verification prior to any disk mutation, Cabinet.dll LZMS streaming decompression.
#define UNICODE
#define _UNICODE
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <commctrl.h>
#include <compressapi.h>
#include <objbase.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shobjidl.h>

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <functional>
#include <string>
#include <thread>
#include <unordered_set>
#include <vector>

namespace {

constexpr wchar_t kChannelMutex[] = L"Local\\SkynetVS.Desktop06.lab";
constexpr wchar_t kDefaultInstallFolder[] = L"SkynetVS Desktop Lab";
constexpr wchar_t kShortcutFileName[] = L"SkynetVS Desktop Lab.lnk";
constexpr wchar_t kUninstallRegKey[] =
    L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\SkynetVSDesktopLab";
constexpr wchar_t kUninstallExeName[] = L"SkynetVS-Uninstall.exe";

constexpr char kTrailerMagic[10] = {'S', 'K', 'Y', 'N', 'S', 'E', 'T', 'U', 'P', '1'};
constexpr char kTrailerEnd[8] = {'E', 'N', 'D', 'S', 'E', 'T', 'U', 'P'};
constexpr uint16_t kFormatVersion = 1;
constexpr uint32_t kPayloadMagic = 0x31505950u;  // "PYP1"
constexpr uint32_t kMaxRawBlockBytes = 16u * 1024u * 1024u;
constexpr uint64_t kMaxMemberBytes = 268435456ull;
constexpr uint32_t kMaxFileCount = 4096u;

constexpr UINT WM_APP_PROGRESS = WM_APP + 101;
constexpr UINT WM_APP_DONE = WM_APP + 102;
#ifndef WM_DPICHANGED
#define WM_DPICHANGED 0x02E0
#endif
#ifndef ODS_NOFOCUSRECT
#define ODS_NOFOCUSRECT 0x0200
#endif

#pragma pack(push, 1)
struct SetupTrailer {
    char magic[10];
    uint16_t format_version;
    uint32_t file_count;
    uint64_t stub_size;
    uint64_t payload_size;
    uint64_t unpacked_bytes;
    char version[32];
    uint8_t payload_sha256[32];
    uint8_t reserved[16];
    char end_magic[8];
};

struct PayloadHeader {
    uint32_t magic;
    uint32_t block_count;
    uint32_t max_raw_block_size;
    uint32_t flags;
};

struct BlockHeader {
    uint32_t raw_size;
    uint32_t comp_size;
};
#pragma pack(pop)

static_assert(sizeof(SetupTrailer) == 128, "SetupTrailer must be 128 bytes");
static_assert(sizeof(PayloadHeader) == 16, "PayloadHeader must be 16 bytes");
static_assert(sizeof(BlockHeader) == 8, "BlockHeader must be 8 bytes");

struct Options {
    bool verify_payload = false;
    bool silent = false;
    bool uninstall = false;
    bool no_shortcuts = false;
    bool no_registry = false;
    bool no_launch = false;
    bool has_install_dir = false;
    bool has_update_url = false;
    bool has_mutex_name = false;
    std::wstring install_dir;
    std::wstring update_url;
    std::wstring mutex_name;
};

static std::string wide_to_utf8(const std::wstring& s) {
    if (s.empty()) return {};
    int needed = WideCharToMultiByte(
        CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0, nullptr, nullptr);
    if (needed <= 0) return {};
    std::string out(static_cast<size_t>(needed), '\0');
    int written = WideCharToMultiByte(
        CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), needed, nullptr, nullptr);
    if (written <= 0) return {};
    out.resize(static_cast<size_t>(written));
    return out;
}

static std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return {};
    int needed = MultiByteToWideChar(
        CP_UTF8, MB_ERR_INVALID_CHARS, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (needed <= 0) return {};
    std::wstring out(static_cast<size_t>(needed), L'\0');
    int written = MultiByteToWideChar(
        CP_UTF8, MB_ERR_INVALID_CHARS, s.data(), static_cast<int>(s.size()), out.data(), needed);
    if (written <= 0) return {};
    out.resize(static_cast<size_t>(written));
    return out;
}

static void write_std_utf8(DWORD std_id, const std::string& text) {
    HANDLE h = GetStdHandle(std_id);
    if (h == nullptr || h == INVALID_HANDLE_VALUE) return;
    DWORD written = 0;
    WriteFile(h, text.data(), static_cast<DWORD>(text.size()), &written, nullptr);
}

static void write_std_line(DWORD std_id, const std::wstring& line) {
    std::string utf8 = wide_to_utf8(line);
    utf8.push_back('\n');
    write_std_utf8(std_id, utf8);
}

static std::wstring get_env_w(const wchar_t* name) {
    DWORD needed = GetEnvironmentVariableW(name, nullptr, 0);
    if (needed == 0) return {};
    std::wstring buf(needed, L'\0');
    DWORD got = GetEnvironmentVariableW(name, buf.data(), needed);
    if (got == 0 || got >= needed) return {};
    buf.resize(got);
    return buf;
}

static std::wstring self_exe_path() {
    std::wstring buf(32768, L'\0');
    DWORD len = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size()));
    if (len == 0 || len >= buf.size()) return {};
    buf.resize(len);
    return buf;
}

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

static std::wstring strip_trailing_sep(std::wstring p) {
    while (p.size() > 3 && (p.back() == L'\\' || p.back() == L'/')) {
        p.pop_back();
    }
    return p;
}

static std::wstring dirname_w(const std::wstring& path) {
    std::wstring p = strip_trailing_sep(path);
    size_t pos = p.find_last_of(L"\\/");
    if (pos == std::wstring::npos) return {};
    if (pos == 2 && p.size() >= 3 && p[1] == L':') return p.substr(0, 3);
    return strip_trailing_sep(p.substr(0, pos));
}

static std::wstring basename_w(const std::wstring& path) {
    std::wstring p = strip_trailing_sep(path);
    size_t pos = p.find_last_of(L"\\/");
    return (pos == std::wstring::npos) ? p : p.substr(pos + 1);
}

static std::wstring normcase_w(std::wstring s) {
    for (wchar_t& ch : s) {
        if (ch == L'/') ch = L'\\';
    }
    if (!s.empty()) {
        CharLowerBuffW(s.data(), static_cast<DWORD>(s.size()));
    }
    return strip_trailing_sep(s);
}

static std::string lower_ascii(std::string s) {
    for (char& c : s) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return s;
}

static std::string trim_ascii(const std::string& s) {
    size_t b = 0;
    size_t e = s.size();
    while (b < e && (s[b] == ' ' || s[b] == '\t' || s[b] == '\r' || s[b] == '\n')) ++b;
    while (e > b && (s[e - 1] == ' ' || s[e - 1] == '\t' || s[e - 1] == '\r' || s[e - 1] == '\n')) --e;
    return s.substr(b, e - b);
}

static bool is_reparse_point_path(const std::wstring& path) {
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
}

static bool path_exists_w(const std::wstring& path) {
    return GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES;
}

static bool is_dir_plain(const std::wstring& path) {
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES &&
           (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0 &&
           (attrs & FILE_ATTRIBUTE_REPARSE_POINT) == 0;
}

static bool is_file_plain(const std::wstring& path) {
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES &&
           (attrs & FILE_ATTRIBUTE_DIRECTORY) == 0 &&
           (attrs & FILE_ATTRIBUTE_REPARSE_POINT) == 0;
}

static bool is_absolute_drive_path(const std::wstring& path) {
    return path.size() >= 3 &&
           ((path[0] >= L'A' && path[0] <= L'Z') || (path[0] >= L'a' && path[0] <= L'z')) &&
           path[1] == L':' &&
           (path[2] == L'\\' || path[2] == L'/');
}

static bool has_dotdot_segment_w(const std::wstring& path) {
    size_t i = 0;
    while (i < path.size()) {
        size_t j = path.find_first_of(L"\\/", i);
        std::wstring seg = (j == std::wstring::npos) ? path.substr(i) : path.substr(i, j - i);
        if (seg == L"..") return true;
        if (j == std::wstring::npos) break;
        i = j + 1;
    }
    return false;
}

static bool check_no_reparse_ancestors(const std::wstring& path, std::wstring& err) {
    if (!is_absolute_drive_path(path) || has_dotdot_segment_w(path)) {
        err = L"Некорректный абсолютный путь каталога.";
        return false;
    }
    std::wstring norm = strip_trailing_sep(full_path_w(path));
    size_t pos = 3;
    while (true) {
        size_t slash = norm.find(L'\\', pos);
        std::wstring prefix = (slash == std::wstring::npos) ? norm : norm.substr(0, slash);
        if (is_reparse_point_path(prefix)) {
            err = L"Обнаружена недопустимая символическая ссылка или junction в пути: " + prefix;
            return false;
        }
        if (slash == std::wstring::npos) break;
        pos = slash + 1;
    }
    return true;
}

static bool ensure_dir_chain_plain(const std::wstring& dir, std::wstring& err) {
    if (!check_no_reparse_ancestors(dir, err)) return false;
    std::wstring norm = strip_trailing_sep(full_path_w(dir));
    size_t pos = 3;
    while (true) {
        size_t slash = norm.find(L'\\', pos);
        std::wstring prefix = (slash == std::wstring::npos) ? norm : norm.substr(0, slash);
        DWORD attrs = GetFileAttributesW(prefix.c_str());
        if (attrs == INVALID_FILE_ATTRIBUTES) {
            if (!CreateDirectoryW(prefix.c_str(), nullptr)) {
                DWORD gle = GetLastError();
                if (gle != ERROR_ALREADY_EXISTS) {
                    err = L"Не удалось создать каталог: " + prefix;
                    return false;
                }
            }
            attrs = GetFileAttributesW(prefix.c_str());
        }
        if (attrs == INVALID_FILE_ATTRIBUTES ||
            (attrs & FILE_ATTRIBUTE_DIRECTORY) == 0 ||
            (attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0) {
            err = L"Недопустимый каталог или символическая ссылка: " + prefix;
            return false;
        }
        if (slash == std::wstring::npos) break;
        pos = slash + 1;
    }
    return true;
}

struct ComScope {
    bool inited = false;
    ComScope() {
        HRESULT hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
        inited = (hr == S_OK || hr == S_FALSE);
    }
    ~ComScope() {
        if (inited) CoUninitialize();
    }
};

static std::wstring real_known_local_appdata() {
    PWSTR known_prof = nullptr;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_Profile, KF_FLAG_DONT_VERIFY, nullptr, &known_prof)) && known_prof) {
        std::wstring out = strip_trailing_sep(full_path_w(known_prof)) + L"\\AppData\\Local";
        CoTaskMemFree(known_prof);
        return out;
    }
    PWSTR known = nullptr;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, KF_FLAG_DONT_VERIFY, nullptr, &known)) && known) {
        std::wstring out(known);
        CoTaskMemFree(known);
        return strip_trailing_sep(full_path_w(out));
    }
    return {};
}

static bool resolve_effective_mutex(
    const Options& opts,
    const std::wstring& local_appdata,
    const std::wstring& install_dir,
    std::wstring& out_mutex,
    std::wstring& err) {
    if (!opts.has_mutex_name) {
        out_mutex = kChannelMutex;
        return true;
    }
    constexpr wchar_t kTestPref[] = L"Local\\SkynetVS.Test.";
    if (!opts.silent ||
        opts.mutex_name.size() <= std::wcslen(kTestPref) ||
        opts.mutex_name.compare(0, std::wcslen(kTestPref), kTestPref) != 0) {
        err = L"Параметр --mutex-name допускается только в режиме --silent с префиксом Local\\SkynetVS.Test.";
        return false;
    }
    std::wstring real_la = real_known_local_appdata();
    if (real_la.empty() || local_appdata.empty()) {
        err = L"Не удалось подтвердить изоляцию LOCALAPPDATA для --mutex-name.";
        return false;
    }
    std::wstring real_norm = normcase_w(real_la);
    std::wstring env_norm = normcase_w(full_path_w(local_appdata));
    std::wstring inst_norm = normcase_w(full_path_w(install_dir));
    std::wstring real_pref = real_norm + L"\\";
    bool env_in_real = (env_norm == real_norm) ||
                       (env_norm.size() >= real_pref.size() && env_norm.compare(0, real_pref.size(), real_pref) == 0);
    bool inst_in_real = (inst_norm == real_norm) ||
                        (inst_norm.size() >= real_pref.size() && inst_norm.compare(0, real_pref.size(), real_pref) == 0);
    if (env_in_real || inst_in_real) {
        err = L"Параметр --mutex-name запрещён для реального каталога LOCALAPPDATA владельца.";
        return false;
    }
    out_mutex = opts.mutex_name;
    return true;
}

static bool is_app_running_mutex(const std::wstring& mutex_name, std::wstring& err) {
    SetLastError(0);
    HANDLE h = OpenMutexW(SYNCHRONIZE, FALSE, mutex_name.c_str());
    if (h != nullptr) {
        CloseHandle(h);
        err = L"SkynetVS сейчас запущен. Закройте программу через меню трея и повторите операцию.";
        return true;
    }
    DWORD gle = GetLastError();
    if (gle != ERROR_FILE_NOT_FOUND) {
        err = L"Не удалось проверить активный экземпляр SkynetVS (код Windows " +
              std::to_wstring(gle) + L").";
        return true;
    }
    return false;
}

class Sha256Hasher {
public:
    Sha256Hasher() = default;
    ~Sha256Hasher() { cleanup(); }

    Sha256Hasher(const Sha256Hasher&) = delete;
    Sha256Hasher& operator=(const Sha256Hasher&) = delete;

    bool init() {
        cleanup();
        if (BCryptOpenAlgorithmProvider(&alg_, BCRYPT_SHA256_ALGORITHM, nullptr, 0) != 0) {
            return false;
        }
        DWORD obj_len = 0;
        DWORD cb = 0;
        if (BCryptGetProperty(
                alg_, BCRYPT_OBJECT_LENGTH, reinterpret_cast<PUCHAR>(&obj_len),
                sizeof(obj_len), &cb, 0) != 0 ||
            obj_len == 0) {
            cleanup();
            return false;
        }
        obj_.resize(obj_len);
        if (BCryptCreateHash(alg_, &hash_, obj_.data(), obj_len, nullptr, 0, 0) != 0) {
            cleanup();
            return false;
        }
        return true;
    }

    bool update(const void* data, size_t len) {
        if (!hash_) return false;
        if (len == 0) return true;
        const uint8_t* ptr = static_cast<const uint8_t*>(data);
        while (len > 0) {
            ULONG chunk = static_cast<ULONG>(std::min<size_t>(len, 16u * 1024u * 1024u));
            if (BCryptHashData(hash_, const_cast<PUCHAR>(ptr), chunk, 0) != 0) return false;
            ptr += chunk;
            len -= chunk;
        }
        return true;
    }

    bool finish(uint8_t out[32]) {
        if (!hash_) return false;
        return BCryptFinishHash(hash_, out, 32, 0) == 0;
    }

private:
    void cleanup() {
        if (hash_) {
            BCryptDestroyHash(hash_);
            hash_ = nullptr;
        }
        if (alg_) {
            BCryptCloseAlgorithmProvider(alg_, 0);
            alg_ = nullptr;
        }
        obj_.clear();
    }

    BCRYPT_ALG_HANDLE alg_ = nullptr;
    BCRYPT_HASH_HANDLE hash_ = nullptr;
    std::vector<uint8_t> obj_;
};

static bool sha256_buffer(const void* data, size_t len, uint8_t out[32]) {
    Sha256Hasher h;
    return h.init() && h.update(data, len) && h.finish(out);
}

static std::string hex_encode(const uint8_t* data, size_t len) {
    static constexpr char kHex[] = "0123456789abcdef";
    std::string out;
    out.reserve(len * 2);
    for (size_t i = 0; i < len; ++i) {
        out.push_back(kHex[data[i] >> 4]);
        out.push_back(kHex[data[i] & 0x0F]);
    }
    return out;
}

static bool constant_time_eq_32(const uint8_t a[32], const uint8_t b[32]) {
    uint8_t diff = 0;
    for (int i = 0; i < 32; ++i) diff |= static_cast<uint8_t>(a[i] ^ b[i]);
    return diff == 0;
}

static bool parse_semver_ascii(const std::string& s, uint32_t out[3]) {
    size_t p1 = s.find('.');
    if (p1 == std::string::npos) return false;
    size_t p2 = s.find('.', p1 + 1);
    if (p2 == std::string::npos) return false;
    if (s.find('.', p2 + 1) != std::string::npos) return false;
    std::string parts[3] = {s.substr(0, p1), s.substr(p1 + 1, p2 - p1 - 1), s.substr(p2 + 1)};
    for (int i = 0; i < 3; ++i) {
        if (parts[i].empty() || parts[i].size() > 6) return false;
        if (parts[i].size() > 1 && parts[i][0] == '0') return false;
        uint32_t val = 0;
        for (char c : parts[i]) {
            if (c < '0' || c > '9') return false;
            val = val * 10u + static_cast<uint32_t>(c - '0');
        }
        out[i] = val;
    }
    return true;
}

static int compare_semver(const uint32_t a[3], const uint32_t b[3]) {
    for (int i = 0; i < 3; ++i) {
        if (a[i] < b[i]) return -1;
        if (a[i] > b[i]) return 1;
    }
    return 0;
}

static bool read_all_handle(HANDLE h, void* dst, size_t len) {
    uint8_t* ptr = static_cast<uint8_t*>(dst);
    while (len > 0) {
        DWORD chunk = static_cast<DWORD>(std::min<size_t>(len, 1024u * 1024u));
        DWORD got = 0;
        if (!ReadFile(h, ptr, chunk, &got, nullptr) || got == 0) return false;
        ptr += got;
        len -= got;
    }
    return true;
}

static bool write_all_handle(HANDLE h, const void* src, size_t len) {
    const uint8_t* ptr = static_cast<const uint8_t*>(src);
    while (len > 0) {
        DWORD chunk = static_cast<DWORD>(std::min<size_t>(len, 1024u * 1024u));
        DWORD put = 0;
        if (!WriteFile(h, ptr, chunk, &put, nullptr) || put != chunk) return false;
        ptr += put;
        len -= put;
    }
    return true;
}

static bool seek_handle(HANDLE h, uint64_t offset) {
    LARGE_INTEGER li{};
    li.QuadPart = static_cast<LONGLONG>(offset);
    return SetFilePointerEx(h, li, nullptr, FILE_BEGIN) != 0;
}

static bool read_trailer(HANDLE exe_file, SetupTrailer& out, std::string& version_out, std::wstring& err) {
    LARGE_INTEGER fsz{};
    if (!GetFileSizeEx(exe_file, &fsz) || fsz.QuadPart < static_cast<LONGLONG>(sizeof(SetupTrailer))) {
        err = L"Файл установщика не содержит встроенного пакета SKYNSETUP1.";
        return false;
    }
    uint64_t total_size = static_cast<uint64_t>(fsz.QuadPart);
    if (!seek_handle(exe_file, total_size - sizeof(SetupTrailer)) ||
        !read_all_handle(exe_file, &out, sizeof(SetupTrailer))) {
        err = L"Не удалось прочитать заголовок SKYNSETUP1.";
        return false;
    }
    if (std::memcmp(out.magic, kTrailerMagic, sizeof(kTrailerMagic)) != 0 ||
        std::memcmp(out.end_magic, kTrailerEnd, sizeof(kTrailerEnd)) != 0 ||
        out.format_version != kFormatVersion) {
        err = L"Некорректная сигнатура контейнера SKYNSETUP1.";
        return false;
    }
    for (uint8_t b : out.reserved) {
        if (b != 0) {
            err = L"Повреждены служебные поля контейнера SKYNSETUP1.";
            return false;
        }
    }
    if (out.stub_size < 4096ull ||
        out.payload_size < sizeof(PayloadHeader) ||
        out.unpacked_bytes < 4ull ||
        out.file_count < 2u ||
        out.file_count > kMaxFileCount ||
        out.stub_size > total_size ||
        out.payload_size > total_size - out.stub_size ||
        out.stub_size + out.payload_size + sizeof(SetupTrailer) != total_size) {
        err = L"Размеры контейнера SKYNSETUP1 не согласуются с размером файла.";
        return false;
    }
    size_t vlen = 0;
    while (vlen < sizeof(out.version) && out.version[vlen] != '\0') ++vlen;
    if (vlen == 0 || vlen == sizeof(out.version)) {
        err = L"Некорректная версия выпуска в контейнере SKYNSETUP1.";
        return false;
    }
    for (size_t i = vlen; i < sizeof(out.version); ++i) {
        if (out.version[i] != '\0') {
            err = L"Повреждено поле версии в контейнере SKYNSETUP1.";
            return false;
        }
    }
    std::string ver(out.version, vlen);
    uint32_t parsed_ver[3]{};
    if (!parse_semver_ascii(ver, parsed_ver)) {
        err = L"Некорректный формат версии выпуска в контейнере SKYNSETUP1.";
        return false;
    }
    version_out = ver;
    return true;
}

static bool verify_payload_sha256(
    HANDLE exe_file,
    const SetupTrailer& trailer,
    const std::function<void(int, const std::wstring&)>& on_progress,
    std::wstring& err) {
    if (!seek_handle(exe_file, trailer.stub_size)) {
        err = L"Не удалось перейти к началу полезной нагрузки.";
        return false;
    }
    Sha256Hasher hasher;
    if (!hasher.init()) {
        err = L"Не удалось инициализировать bcrypt SHA-256.";
        return false;
    }
    std::vector<uint8_t> buf(256 * 1024);
    uint64_t left = trailer.payload_size;
    uint64_t done = 0;
    int last_pct = -1;
    while (left > 0) {
        size_t chunk = static_cast<size_t>(std::min<uint64_t>(left, buf.size()));
        if (!read_all_handle(exe_file, buf.data(), chunk)) {
            err = L"Ошибка чтения полезной нагрузки установщика.";
            return false;
        }
        if (!hasher.update(buf.data(), chunk)) {
            err = L"Ошибка расчёта контрольной суммы SHA-256.";
            return false;
        }
        left -= chunk;
        done += chunk;
        if (on_progress) {
            int pct = static_cast<int>((done * 25ull) / std::max<uint64_t>(1ull, trailer.payload_size));
            if (pct != last_pct) {
                last_pct = pct;
                on_progress(pct, L"Проверка целостности пакета (SHA-256)...");
            }
        }
    }
    uint8_t actual[32]{};
    if (!hasher.finish(actual)) {
        err = L"Не удалось завершить расчёт SHA-256.";
        return false;
    }
    if (!constant_time_eq_32(actual, trailer.payload_sha256)) {
        err = L"Пакет установщика повреждён: контрольная сумма SHA-256 не совпадает.";
        return false;
    }
    return true;
}

static bool is_reserved_dos_name(const std::string& seg) {
    std::string base = seg;
    size_t dot = base.find('.');
    if (dot != std::string::npos) base.resize(dot);
    std::string up;
    up.reserve(base.size());
    for (char c : base) {
        up.push_back((c >= 'a' && c <= 'z') ? static_cast<char>(c - 'a' + 'A') : c);
    }
    if (up == "CON" || up == "PRN" || up == "AUX" || up == "NUL") return true;
    if (up.size() == 4 && (up.compare(0, 3, "COM") == 0 || up.compare(0, 3, "LPT") == 0) &&
        up[3] >= '1' && up[3] <= '9') {
        return true;
    }
    return false;
}

static bool validate_archive_rel_path(const std::string& rel, std::wstring& err) {
    if (rel.empty() || rel.size() > 220) {
        err = L"Некорректная длина пути внутри архива.";
        return false;
    }
    if (rel != "SkynetVS.exe" && rel.compare(0, 10, "_internal/") != 0) {
        err = L"Недопустимый корневой файл внутри пакета.";
        return false;
    }
    int depth = 0;
    size_t start = 0;
    while (start <= rel.size()) {
        size_t slash = rel.find('/', start);
        std::string seg = (slash == std::string::npos) ? rel.substr(start) : rel.substr(start, slash - start);
        if (seg.empty() || seg == "." || seg == ".." || seg.back() == '.' || seg.back() == ' ' ||
            is_reserved_dos_name(seg)) {
            err = L"Недопустимый сегмент пути внутри пакета.";
            return false;
        }
        for (unsigned char ch : seg) {
            bool ok = (ch >= 'A' && ch <= 'Z') ||
                      (ch >= 'a' && ch <= 'z') ||
                      (ch >= '0' && ch <= '9') ||
                      ch == '_' || ch == '+' || ch == '(' || ch == ')' ||
                      ch == '.' || ch == ' ' || ch == '-';
            if (!ok) {
                err = L"Недопустимый символ в имени файла пакета.";
                return false;
            }
        }
        ++depth;
        if (depth > 22) {
            err = L"Слишком глубокая вложенность пути в пакете.";
            return false;
        }
        if (slash == std::string::npos) break;
        start = slash + 1;
    }
    return true;
}

class LzmsBlockReader {
public:
    LzmsBlockReader(
        HANDLE file,
        uint64_t payload_offset,
        uint64_t payload_size,
        const std::function<void(int, const std::wstring&)>& on_progress)
        : file_(file), payload_offset_(payload_offset), payload_size_(payload_size), on_progress_(on_progress) {}

    ~LzmsBlockReader() {
        if (decomp_) CloseDecompressor(decomp_);
    }

    bool init(std::wstring& err) {
        if (!seek_handle(file_, payload_offset_)) {
            err = L"Не удалось позиционировать поток полезной нагрузки.";
            return false;
        }
        if (!read_all_handle(file_, &hdr_, sizeof(hdr_))) {
            err = L"Не удалось прочитать заголовок сжатых блоков.";
            return false;
        }
        if (hdr_.magic != kPayloadMagic ||
            hdr_.block_count == 0 ||
            hdr_.block_count > 4096u ||
            hdr_.max_raw_block_size < 1024u ||
            hdr_.max_raw_block_size > kMaxRawBlockBytes ||
            hdr_.flags != 0) {
            err = L"Некорректный заголовок потока сжатых блоков.";
            return false;
        }
        payload_pos_ = sizeof(hdr_);
        if (!CreateDecompressor(COMPRESS_ALGORITHM_LZMS, nullptr, &decomp_)) {
            err = L"Не удалось инициализировать системный декомпрессор Cabinet.dll LZMS.";
            return false;
        }
        raw_buf_.resize(hdr_.max_raw_block_size);
        return true;
    }

    bool read_exact(void* dst, size_t n, std::wstring& err) {
        uint8_t* out = static_cast<uint8_t*>(dst);
        while (n > 0) {
            if (raw_pos_ == raw_len_) {
                if (!load_next_block(err)) return false;
            }
            size_t avail = raw_len_ - raw_pos_;
            size_t take = std::min(n, avail);
            std::memcpy(out, raw_buf_.data() + raw_pos_, take);
            raw_pos_ += take;
            out += take;
            n -= take;
        }
        return true;
    }

    bool stream_to_file_or_skip(HANDLE out_file, uint64_t n, std::wstring& err) {
        while (n > 0) {
            if (raw_pos_ == raw_len_) {
                if (!load_next_block(err)) return false;
            }
            size_t avail = raw_len_ - raw_pos_;
            size_t take = static_cast<size_t>(std::min<uint64_t>(n, avail));
            if (out_file != INVALID_HANDLE_VALUE) {
                if (!write_all_handle(out_file, raw_buf_.data() + raw_pos_, take)) {
                    err = L"Ошибка записи распаковываемого файла на диск.";
                    return false;
                }
            }
            raw_pos_ += take;
            n -= take;
        }
        return true;
    }

    bool verify_eof(uint64_t expected_unpacked, std::wstring& err) const {
        if (raw_pos_ != raw_len_ ||
            next_block_ != hdr_.block_count ||
            payload_pos_ != payload_size_ ||
            total_unpacked_ != expected_unpacked) {
            err = L"Несоответствие размера распакованного потока SKYNSETUP1.";
            return false;
        }
        return true;
    }

private:
    bool load_next_block(std::wstring& err) {
        if (next_block_ >= hdr_.block_count) {
            err = L"Неожиданный конец сжатого потока.";
            return false;
        }
        if (payload_pos_ + sizeof(BlockHeader) > payload_size_) {
            err = L"Усечённый заголовок сжатого блока.";
            return false;
        }
        BlockHeader bh{};
        if (!read_all_handle(file_, &bh, sizeof(bh))) {
            err = L"Ошибка чтения заголовка сжатого блока.";
            return false;
        }
        payload_pos_ += sizeof(bh);
        if (bh.raw_size == 0 ||
            bh.raw_size > hdr_.max_raw_block_size ||
            bh.comp_size == 0 ||
            bh.comp_size > hdr_.max_raw_block_size + 1048576u ||
            payload_pos_ + bh.comp_size > payload_size_) {
            err = L"Некорректный размер сжатого блока.";
            return false;
        }
        comp_buf_.resize(bh.comp_size);
        if (!read_all_handle(file_, comp_buf_.data(), bh.comp_size)) {
            err = L"Ошибка чтения данных сжатого блока.";
            return false;
        }
        payload_pos_ += bh.comp_size;
        SIZE_T decomp_out = 0;
        if (!Decompress(
                decomp_,
                comp_buf_.data(),
                bh.comp_size,
                raw_buf_.data(),
                bh.raw_size,
                &decomp_out) ||
            decomp_out != bh.raw_size) {
            err = L"Ошибка декомпрессии LZMS (Cabinet.dll).";
            return false;
        }
        raw_pos_ = 0;
        raw_len_ = bh.raw_size;
        total_unpacked_ += bh.raw_size;
        ++next_block_;
        if (on_progress_) {
            int pct = 25 + static_cast<int>((static_cast<uint64_t>(next_block_) * 67ull) /
                                            std::max<uint32_t>(1u, hdr_.block_count));
            on_progress_(pct, L"Распаковка файлов (" + std::to_wstring(pct) + L"%)...");
        }
        return true;
    }

    HANDLE file_ = INVALID_HANDLE_VALUE;
    uint64_t payload_offset_ = 0;
    uint64_t payload_size_ = 0;
    uint64_t payload_pos_ = 0;
    PayloadHeader hdr_{};
    DECOMPRESSOR_HANDLE decomp_ = nullptr;
    std::vector<uint8_t> comp_buf_;
    std::vector<uint8_t> raw_buf_;
    size_t raw_pos_ = 0;
    size_t raw_len_ = 0;
    uint32_t next_block_ = 0;
    uint64_t total_unpacked_ = 0;
    std::function<void(int, const std::wstring&)> on_progress_;
};

static bool unpack_or_verify_stream(
    HANDLE exe_file,
    const SetupTrailer& trailer,
    bool extract_to_disk,
    const std::wstring& stage_dir,
    const std::function<void(int, const std::wstring&)>& on_progress,
    std::wstring& err) {
    LzmsBlockReader reader(exe_file, trailer.stub_size, trailer.payload_size, on_progress);
    if (!reader.init(err)) return false;

    uint32_t stream_file_count = 0;
    if (!reader.read_exact(&stream_file_count, sizeof(stream_file_count), err)) return false;
    if (stream_file_count != trailer.file_count) {
        err = L"Число файлов в потоке не совпадает с заголовком SKYNSETUP1.";
        return false;
    }

    std::unordered_set<std::string> seen_lower;
    seen_lower.reserve(stream_file_count * 2u);
    bool seen_exe = false;
    bool seen_receipt = false;

    for (uint32_t i = 0; i < stream_file_count; ++i) {
        uint16_t rel_len = 0;
        uint64_t fsize = 0;
        if (!reader.read_exact(&rel_len, sizeof(rel_len), err) ||
            !reader.read_exact(&fsize, sizeof(fsize), err)) {
            return false;
        }
        if (rel_len == 0 || rel_len > 220 || fsize > kMaxMemberBytes) {
            err = L"Некорректный заголовок файла внутри пакета.";
            return false;
        }
        std::string rel(rel_len, '\0');
        if (!reader.read_exact(rel.data(), rel_len, err)) return false;
        if (!validate_archive_rel_path(rel, err)) return false;
        std::string rel_low = lower_ascii(rel);
        if (!seen_lower.insert(rel_low).second) {
            err = L"Дублирующийся файл внутри пакета.";
            return false;
        }
        if (rel == "SkynetVS.exe") seen_exe = true;
        if (rel == "_internal/desktop-build.json") seen_receipt = true;

        HANDLE out_h = INVALID_HANDLE_VALUE;
        if (extract_to_disk) {
            std::wstring rel_w = utf8_to_wide(rel);
            for (wchar_t& ch : rel_w) {
                if (ch == L'/') ch = L'\\';
            }
            std::wstring dest = stage_dir + L"\\" + rel_w;
            if (dest.size() >= 258) {
                err = L"Слишком длинный путь установки. Выберите более короткий локальный каталог.";
                return false;
            }
            std::wstring parent = dirname_w(dest);
            if (!ensure_dir_chain_plain(parent, err)) return false;
            if (is_reparse_point_path(dest)) {
                err = L"Недопустимая символическая ссылка в целевом пути.";
                return false;
            }
            out_h = CreateFileW(
                dest.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
            if (out_h == INVALID_HANDLE_VALUE) {
                err = L"Не удалось создать файл при распаковке: " + dest;
                return false;
            }
        }

        bool stream_ok = reader.stream_to_file_or_skip(out_h, fsize, err);
        if (out_h != INVALID_HANDLE_VALUE) CloseHandle(out_h);
        if (!stream_ok) return false;
    }

    if (!seen_exe || !seen_receipt) {
        err = L"Комплект программы неполон (отсутствует SkynetVS.exe или desktop-build.json).";
        return false;
    }
    return reader.verify_eof(trailer.unpacked_bytes, err);
}

static bool write_file_atomic(const std::wstring& target_path, const void* data, size_t len, std::wstring& err) {
    std::wstring parent = dirname_w(target_path);
    if (!ensure_dir_chain_plain(parent, err)) return false;
    if (is_reparse_point_path(target_path)) {
        err = L"Обнаружена недопустимая ссылка в целевом файле.";
        return false;
    }
    std::wstring tmp = parent + L"\\.skynetvs-tmp-" + std::to_wstring(GetCurrentProcessId()) +
                       L"-" + std::to_wstring(GetTickCount64()) + L".tmp";
    HANDLE h = CreateFileW(tmp.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        err = L"Не удалось создать временный файл: " + tmp;
        return false;
    }
    bool ok = write_all_handle(h, data, len) && FlushFileBuffers(h) != 0;
    CloseHandle(h);
    if (!ok) {
        DeleteFileW(tmp.c_str());
        err = L"Ошибка записи файла: " + target_path;
        return false;
    }
    if (!MoveFileExW(tmp.c_str(), target_path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(tmp.c_str());
        err = L"Не удалось атомарно сохранить файл: " + target_path;
        return false;
    }
    return true;
}

static bool copy_file_atomic(const std::wstring& src_path, const std::wstring& dst_path, std::wstring& err) {
    if (!is_file_plain(src_path)) {
        err = L"Отсутствует исходный файл для копирования: " + src_path;
        return false;
    }
    HANDLE h = CreateFileW(src_path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        err = L"Не удалось открыть файл: " + src_path;
        return false;
    }
    LARGE_INTEGER sz{};
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || sz.QuadPart > 16 * 1024 * 1024) {
        CloseHandle(h);
        err = L"Некорректный размер файла: " + src_path;
        return false;
    }
    std::vector<uint8_t> buf(static_cast<size_t>(sz.QuadPart));
    bool ok = buf.empty() || read_all_handle(h, buf.data(), buf.size());
    CloseHandle(h);
    if (!ok) {
        err = L"Не удалось прочитать файл: " + src_path;
        return false;
    }
    return write_file_atomic(dst_path, buf.data(), buf.size(), err);
}

static bool copy_stub_uninstaller(
    HANDLE exe_file,
    uint64_t stub_size,
    const std::wstring& dst_path,
    std::wstring& err) {
    if (!seek_handle(exe_file, 0)) {
        err = L"Не удалось позиционировать начало стаба.";
        return false;
    }
    if (is_reparse_point_path(dst_path)) {
        err = L"Недопустимая ссылка для SkynetVS-Uninstall.exe.";
        return false;
    }
    HANDLE out = CreateFileW(dst_path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (out == INVALID_HANDLE_VALUE) {
        err = L"Не удалось создать SkynetVS-Uninstall.exe.";
        return false;
    }
    std::vector<uint8_t> buf(256 * 1024);
    uint64_t left = stub_size;
    bool ok = true;
    while (left > 0) {
        size_t chunk = static_cast<size_t>(std::min<uint64_t>(left, buf.size()));
        if (!read_all_handle(exe_file, buf.data(), chunk) || !write_all_handle(out, buf.data(), chunk)) {
            ok = false;
            break;
        }
        left -= chunk;
    }
    if (ok) ok = FlushFileBuffers(out) != 0;
    CloseHandle(out);
    if (!ok) {
        DeleteFileW(dst_path.c_str());
        err = L"Ошибка записи деинсталлятора SkynetVS-Uninstall.exe.";
        return false;
    }
    return true;
}

static bool delete_file_retry(const std::wstring& path) {
    SetFileAttributesW(path.c_str(), FILE_ATTRIBUTE_NORMAL);
    for (int attempt = 0; attempt < 30; ++attempt) {
        if (DeleteFileW(path.c_str())) return true;
        DWORD gle = GetLastError();
        if (gle == ERROR_FILE_NOT_FOUND || gle == ERROR_PATH_NOT_FOUND) return true;
        if (gle != ERROR_ACCESS_DENIED && gle != ERROR_SHARING_VIOLATION) return false;
        Sleep(50);
    }
    return false;
}

static bool remove_dir_retry(const std::wstring& path) {
    SetFileAttributesW(path.c_str(), FILE_ATTRIBUTE_NORMAL);
    for (int attempt = 0; attempt < 30; ++attempt) {
        if (RemoveDirectoryW(path.c_str())) return true;
        DWORD gle = GetLastError();
        if (gle == ERROR_FILE_NOT_FOUND || gle == ERROR_PATH_NOT_FOUND) return true;
        if (gle != ERROR_ACCESS_DENIED && gle != ERROR_SHARING_VIOLATION && gle != ERROR_DIR_NOT_EMPTY) return false;
        Sleep(50);
    }
    return false;
}

static bool remove_tree_plain(const std::wstring& dir, const std::wstring& skip_file_norm = L"") {
    DWORD attrs = GetFileAttributesW(dir.c_str());
    if (attrs == INVALID_FILE_ATTRIBUTES) return true;
    if ((attrs & FILE_ATTRIBUTE_REPARSE_POINT) != 0) return false;
    if ((attrs & FILE_ATTRIBUTE_DIRECTORY) == 0) {
        if (!skip_file_norm.empty() && normcase_w(full_path_w(dir)) == skip_file_norm) return true;
        return delete_file_retry(dir);
    }
    std::wstring pattern = strip_trailing_sep(dir) + L"\\*";
    WIN32_FIND_DATAW fd{};
    HANDLE fh = FindFirstFileW(pattern.c_str(), &fd);
    bool all_ok = true;
    if (fh != INVALID_HANDLE_VALUE) {
        do {
            if (std::wcscmp(fd.cFileName, L".") == 0 || std::wcscmp(fd.cFileName, L"..") == 0) continue;
            std::wstring child = strip_trailing_sep(dir) + L"\\" + fd.cFileName;
            if ((fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0) {
                all_ok = false;
                continue;
            }
            if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
                if (!remove_tree_plain(child, skip_file_norm)) all_ok = false;
            } else {
                if (!skip_file_norm.empty() && normcase_w(full_path_w(child)) == skip_file_norm) continue;
                if (!delete_file_retry(child)) all_ok = false;
            }
        } while (FindNextFileW(fh, &fd));
        FindClose(fh);
    }
    std::wstring dir_norm_slash = normcase_w(full_path_w(dir)) + L"\\";
    bool keep_dir = !skip_file_norm.empty() &&
                    skip_file_norm.size() > dir_norm_slash.size() &&
                    skip_file_norm.compare(0, dir_norm_slash.size(), dir_norm_slash) == 0;
    if (!keep_dir) {
        if (!remove_dir_retry(dir)) all_ok = false;
    }
    return all_ok;
}

static bool normalize_installer_update_url(
    const std::wstring& raw_w,
    std::string& canonical_out,
    bool& is_reset_out,
    std::wstring& err) {
    canonical_out.clear();
    is_reset_out = false;
    std::string raw = wide_to_utf8(raw_w);
    for (unsigned char ch : raw) {
        if (ch < 0x20 || ch == 0x7F) {
            err = L"Адрес источника обновлений содержит недопустимые управляющие символы.";
            return false;
        }
    }
    std::string s = trim_ascii(raw);
    if (s.empty()) {
        is_reset_out = true;
        return true;
    }
    std::string low = lower_ascii(s);
    if (low == "default" || low == "local") {
        is_reset_out = true;
        return true;
    }
    for (unsigned char ch : s) {
        if (ch <= 0x20 || ch >= 0x7F || ch == '\\' || ch == '?' || ch == '#' || ch == '@' || ch == '[' || ch == ']') {
            err = L"Адрес источника обновлений содержит недопустимые символы, пробелы, параметры или учётные данные.";
            return false;
        }
    }
    if (low.compare(0, 8, "https://") != 0) {
        err = L"Удалённый источник обновлений обязан использовать защищённый протокол https://.";
        return false;
    }
    std::string rest = s.substr(8);
    size_t slash = rest.find('/');
    std::string netloc = (slash == std::string::npos) ? rest : rest.substr(0, slash);
    std::string path = (slash == std::string::npos) ? "" : rest.substr(slash);
    if (netloc.empty()) {
        err = L"Не указан хост HTTPS-источника обновлений.";
        return false;
    }
    std::string raw_host = netloc;
    int port_num = -1;
    size_t colon = netloc.rfind(':');
    if (colon != std::string::npos) {
        raw_host = netloc.substr(0, colon);
        std::string raw_port = netloc.substr(colon + 1);
        if (raw_port.empty() || raw_port.size() > 5) {
            err = L"Некорректный порт HTTPS-источника обновлений.";
            return false;
        }
        int val = 0;
        for (char c : raw_port) {
            if (c < '0' || c > '9') {
                err = L"Некорректный порт HTTPS-источника обновлений.";
                return false;
            }
            val = val * 10 + (c - '0');
        }
        if (val < 1 || val > 65535) {
            err = L"Порт HTTPS-источника обновлений должен быть в диапазоне 1..65535.";
            return false;
        }
        port_num = val;
    }
    std::string host = lower_ascii(raw_host);
    if (host.empty() || host.size() > 253 || host.find("..") != std::string::npos) {
        err = L"Некорректный хост HTTPS-источника обновлений.";
        return false;
    }
    size_t lstart = 0;
    while (lstart <= host.size()) {
        size_t dot = host.find('.', lstart);
        std::string label = (dot == std::string::npos) ? host.substr(lstart) : host.substr(lstart, dot - lstart);
        if (label.empty() || label.front() == '-' || label.back() == '-') {
            err = L"Некорректный хост HTTPS-источника обновлений.";
            return false;
        }
        for (char c : label) {
            bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-';
            if (!ok) {
                err = L"Некорректный хост HTTPS-источника обновлений.";
                return false;
            }
        }
        if (dot == std::string::npos) break;
        lstart = dot + 1;
    }

    std::string low_path = lower_ascii(path);
    if (path.find("..") != std::string::npos ||
        path.find("//") != std::string::npos ||
        low_path.find("%2e") != std::string::npos ||
        low_path.find("%5c") != std::string::npos ||
        low_path.find("%00") != std::string::npos) {
        err = L"Недопустимый путь в HTTPS-источнике обновлений.";
        return false;
    }
    while (!path.empty() && path.back() == '/') path.pop_back();
    const std::string kRelSuffix = "/release.json";
    if (path.size() >= kRelSuffix.size() &&
        path.compare(path.size() - kRelSuffix.size(), kRelSuffix.size(), kRelSuffix) == 0) {
        path.resize(path.size() - kRelSuffix.size());
    }
    const std::string kChanSuffix = "/v1/lab";
    if (path.size() >= kChanSuffix.size() &&
        path.compare(path.size() - kChanSuffix.size(), kChanSuffix.size(), kChanSuffix) == 0) {
        path.resize(path.size() - kChanSuffix.size());
    }
    while (!path.empty() && path.back() == '/') path.pop_back();

    canonical_out = "https://" + host;
    if (port_num > 0 && port_num != 443) {
        canonical_out += ":" + std::to_string(port_num);
    }
    canonical_out += path;
    return true;
}

static bool extract_json_string_field(const std::string& json_text, const std::string& key, std::string& out_val) {
    std::string needle = "\"" + key + "\"";
    size_t pos = json_text.find(needle);
    if (pos == std::string::npos) return false;
    pos = json_text.find(':', pos + needle.size());
    if (pos == std::string::npos) return false;
    ++pos;
    while (pos < json_text.size() &&
           (json_text[pos] == ' ' || json_text[pos] == '\t' || json_text[pos] == '\r' || json_text[pos] == '\n')) {
        ++pos;
    }
    if (pos >= json_text.size() || json_text[pos] != '"') return false;
    ++pos;
    std::string val;
    while (pos < json_text.size() && json_text[pos] != '"') {
        if (json_text[pos] == '\\' && pos + 1 < json_text.size()) {
            ++pos;
        }
        val.push_back(json_text[pos++]);
    }
    if (pos >= json_text.size() || json_text[pos] != '"') return false;
    out_val = val;
    return true;
}

static bool base64_decode(const std::string& in, std::string& out) {
    static const int8_t kTable[256] = {
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,62,-1,-1,-1,63,52,53,54,55,56,57,58,59,60,61,-1,-1,-1,-2,-1,-1,
        -1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,-1,-1,-1,-1,-1,
        -1,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
        -1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,-1,
    };
    out.clear();
    int val = 0;
    int valb = -8;
    for (unsigned char c : in) {
        int8_t d = kTable[c];
        if (d == -1) return false;
        if (d == -2) break;
        val = (val << 6) + d;
        valb += 6;
        if (valb >= 0) {
            out.push_back(static_cast<char>((val >> valb) & 0xFF));
            valb -= 8;
        }
    }
    return true;
}

static bool read_small_text_file(const std::wstring& path, size_t max_bytes, std::string& out) {
    if (!is_file_plain(path)) return false;
    HANDLE h = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER sz{};
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart <= 0 || static_cast<size_t>(sz.QuadPart) > max_bytes) {
        CloseHandle(h);
        return false;
    }
    out.resize(static_cast<size_t>(sz.QuadPart));
    bool ok = read_all_handle(h, out.data(), out.size());
    CloseHandle(h);
    return ok;
}

static bool is_hex64(const std::string& s) {
    if (s.size() != 64) return false;
    for (char c : s) {
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
    }
    return true;
}

static void reconcile_active_slot(
    const std::wstring& local_appdata,
    const std::wstring& install_dir,
    const std::wstring& outer_profile,
    const std::string& installer_ver_str) {
    uint32_t inst_ver[3]{};
    if (!parse_semver_ascii(installer_ver_str, inst_ver)) return;

    std::wstring base_exe = normcase_w(full_path_w(install_dir + L"\\SkynetVS.exe"));
    std::wstring prof = normcase_w(full_path_w(outer_profile));
    std::string identity = wide_to_utf8(base_exe) + "\nlab\n" + wide_to_utf8(prof);
    uint8_t digest[32]{};
    if (!sha256_buffer(identity.data(), identity.size(), digest)) return;
    std::wstring slot_key = utf8_to_wide(hex_encode(digest, 32).substr(0, 24));

    std::wstring slot_root = local_appdata + L"\\SkynetVS-Packages\\lab\\" + slot_key;
    std::wstring dummy_err;
    if (!check_no_reparse_ancestors(slot_root, dummy_err)) return;
    std::wstring active_json = slot_root + L"\\active.json";
    std::string active_raw;
    if (!read_small_text_file(active_json, 8192, active_raw)) return;

    std::string active_tag;
    if (!extract_json_string_field(active_raw, "active", active_tag)) return;
    if (active_tag == "base" || !is_hex64(active_tag)) return;

    std::wstring slot_dir = slot_root + L"\\" + utf8_to_wide(active_tag.substr(0, 20));
    std::string rel_raw;
    uint32_t slot_ver[3]{};
    bool got_ver = false;
    if (read_small_text_file(slot_dir + L"\\release.json", 8192, rel_raw)) {
        std::string payload_b64;
        std::string payload_json;
        std::string ver_str;
        if (extract_json_string_field(rel_raw, "payload", payload_b64) &&
            base64_decode(payload_b64, payload_json) &&
            extract_json_string_field(payload_json, "version", ver_str) &&
            parse_semver_ascii(ver_str, slot_ver)) {
            got_ver = true;
        }
    }
    if (!got_ver) {
        std::string build_raw;
        std::string ver_str;
        if (read_small_text_file(slot_dir + L"\\app\\_internal\\desktop-build.json", 65536, build_raw) &&
            extract_json_string_field(build_raw, "version", ver_str)) {
            const std::string pref = "Desktop Preview ";
            if (ver_str.compare(0, pref.size(), pref) == 0) {
                ver_str = ver_str.substr(pref.size());
            }
            if (parse_semver_ascii(ver_str, slot_ver)) {
                got_ver = true;
            }
        }
    }
    if (!got_ver) return;

    // Reset active.json to base ONLY if active slot version <= installer version.
    // Never downgrade a newer active slot!
    if (compare_semver(slot_ver, inst_ver) <= 0) {
        const std::string reset_doc = "{\"active\": \"base\", \"previous\": null}";
        write_file_atomic(active_json, reset_doc.data(), reset_doc.size(), dummy_err);
    }
}

static std::wstring resolve_desktop_dir() {
    std::wstring env_profile = get_env_w(L"USERPROFILE");
    PWSTR known_prof = nullptr;
    std::wstring real_profile;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_Profile, 0, nullptr, &known_prof)) && known_prof) {
        real_profile = known_prof;
        CoTaskMemFree(known_prof);
    }
    if (!env_profile.empty() && !real_profile.empty() &&
        normcase_w(full_path_w(env_profile)) != normcase_w(full_path_w(real_profile))) {
        return strip_trailing_sep(full_path_w(env_profile)) + L"\\Desktop";
    }
    PWSTR known_desk = nullptr;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_Desktop, 0, nullptr, &known_desk)) && known_desk) {
        std::wstring desk(known_desk);
        CoTaskMemFree(known_desk);
        return strip_trailing_sep(desk);
    }
    if (!env_profile.empty()) {
        return strip_trailing_sep(full_path_w(env_profile)) + L"\\Desktop";
    }
    return {};
}

static std::wstring resolve_start_menu_dir() {
    std::wstring appdata = get_env_w(L"APPDATA");
    if (appdata.empty()) return {};
    return strip_trailing_sep(full_path_w(appdata)) + L"\\Microsoft\\Windows\\Start Menu\\Programs";
}

static bool create_shortcut_com(
    const std::wstring& lnk_path,
    const std::wstring& target_exe,
    const std::wstring& work_dir,
    const std::wstring& ico_path,
    std::wstring& err) {
    std::wstring parent = dirname_w(lnk_path);
    if (!ensure_dir_chain_plain(parent, err)) return false;
    if (is_reparse_point_path(lnk_path)) {
        err = L"Обнаружена недопустимая символическая ссылка на месте ярлыка.";
        return false;
    }
    IShellLinkW* psl = nullptr;
    HRESULT hr = CoCreateInstance(
        CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_IShellLinkW, reinterpret_cast<void**>(&psl));
    if (FAILED(hr) || !psl) {
        err = L"Не удалось создать COM-объект IShellLinkW.";
        return false;
    }
    psl->SetPath(target_exe.c_str());
    psl->SetWorkingDirectory(work_dir.c_str());
    psl->SetDescription(L"SkynetVS Desktop Lab");
    if (!ico_path.empty()) {
        psl->SetIconLocation(ico_path.c_str(), 0);
    }
    IPersistFile* ppf = nullptr;
    hr = psl->QueryInterface(IID_IPersistFile, reinterpret_cast<void**>(&ppf));
    bool ok = false;
    if (SUCCEEDED(hr) && ppf) {
        ok = SUCCEEDED(ppf->Save(lnk_path.c_str(), TRUE));
        ppf->Release();
    }
    psl->Release();
    if (!ok) {
        err = L"Не удалось сохранить ярлык: " + lnk_path;
    }
    return ok;
}

static void remove_shortcut_if_target_in(const std::wstring& lnk_path, const std::wstring& install_dir) {
    if (!is_file_plain(lnk_path)) return;
    IShellLinkW* psl = nullptr;
    HRESULT hr = CoCreateInstance(
        CLSID_ShellLink, nullptr, CLSCTX_INPROC_SERVER, IID_IShellLinkW, reinterpret_cast<void**>(&psl));
    bool matches = false;
    if (SUCCEEDED(hr) && psl) {
        IPersistFile* ppf = nullptr;
        if (SUCCEEDED(psl->QueryInterface(IID_IPersistFile, reinterpret_cast<void**>(&ppf))) && ppf) {
            if (SUCCEEDED(ppf->Load(lnk_path.c_str(), STGM_READ))) {
                wchar_t target[MAX_PATH * 2]{};
                if (SUCCEEDED(psl->GetPath(target, MAX_PATH * 2, nullptr, SLGP_RAWPATH)) && target[0] != L'\0') {
                    std::wstring t_norm = normcase_w(full_path_w(target));
                    std::wstring d_norm = normcase_w(full_path_w(install_dir)) + L"\\";
                    if (t_norm.size() >= d_norm.size() && t_norm.compare(0, d_norm.size(), d_norm) == 0) {
                        matches = true;
                    }
                }
            }
            ppf->Release();
        }
        psl->Release();
    }
    if (matches) {
        DeleteFileW(lnk_path.c_str());
    }
}

static bool write_uninstall_registry(
    const std::wstring& install_dir,
    const std::wstring& ico_path,
    const std::string& version_str,
    uint64_t unpacked_bytes,
    std::wstring& err) {
    HKEY hKey = nullptr;
    LONG rc = RegCreateKeyExW(
        HKEY_CURRENT_USER, kUninstallRegKey, 0, nullptr, 0, KEY_WRITE, nullptr, &hKey, nullptr);
    if (rc != ERROR_SUCCESS || !hKey) {
        err = L"Не удалось создать запись удаления в реестре HKCU.";
        return false;
    }
    auto set_sz = [&](const wchar_t* name, const std::wstring& val) -> bool {
        DWORD bytes = static_cast<DWORD>((val.size() + 1) * sizeof(wchar_t));
        return RegSetValueExW(
                   hKey, name, 0, REG_SZ, reinterpret_cast<const BYTE*>(val.c_str()), bytes) == ERROR_SUCCESS;
    };
    auto set_dw = [&](const wchar_t* name, DWORD val) -> bool {
        return RegSetValueExW(
                   hKey, name, 0, REG_DWORD, reinterpret_cast<const BYTE*>(&val), sizeof(val)) == ERROR_SUCCESS;
    };

    std::wstring uninst_exe = install_dir + L"\\" + kUninstallExeName;
    std::wstring uninst_cmd = L"\"" + uninst_exe + L"\" --uninstall";
    std::wstring quiet_cmd = L"\"" + uninst_exe + L"\" --uninstall --silent";
    std::wstring display_icon = ico_path + L",0";
    DWORD est_kb = static_cast<DWORD>(std::min<uint64_t>(unpacked_bytes / 1024ull, 0x7FFFFFFFull));

    bool ok = set_sz(L"DisplayName", L"SkynetVS Desktop Lab") &&
              set_sz(L"DisplayVersion", utf8_to_wide(version_str)) &&
              set_sz(L"Publisher", L"SkynetVS") &&
              set_sz(L"DisplayIcon", display_icon) &&
              set_sz(L"InstallLocation", install_dir) &&
              set_sz(L"UninstallString", uninst_cmd) &&
              set_sz(L"QuietUninstallString", quiet_cmd) &&
              set_dw(L"NoModify", 1) &&
              set_dw(L"NoRepair", 1) &&
              set_dw(L"EstimatedSize", est_kb);
    RegCloseKey(hKey);
    if (!ok) {
        err = L"Ошибка записи параметров удаления в реестр HKCU.";
    }
    return ok;
}

static void delete_uninstall_registry() {
    RegDeleteTreeW(HKEY_CURRENT_USER, kUninstallRegKey);
}

static bool perform_install(
    const Options& opts,
    bool create_desktop_shortcut,
    bool launch_after,
    const std::wstring& update_url_input,
    const std::function<void(int, const std::wstring&)>& on_progress,
    std::wstring& err) {
    ComScope com_scope;
    std::wstring local_appdata = get_env_w(L"LOCALAPPDATA");
    if (local_appdata.empty()) {
        err = L"Не задана переменная окружения LOCALAPPDATA.";
        return false;
    }
    local_appdata = strip_trailing_sep(full_path_w(local_appdata));
    if (!check_no_reparse_ancestors(local_appdata, err)) return false;

    std::wstring install_dir = opts.has_install_dir
                                   ? strip_trailing_sep(full_path_w(opts.install_dir))
                                   : (local_appdata + L"\\" + kDefaultInstallFolder);
    if (!check_no_reparse_ancestors(install_dir, err)) return false;
    if (install_dir.size() <= 3 || install_dir.size() > 140) {
        err = L"Недопустимый каталог установки (слишком короткий или слишком длинный).";
        return false;
    }

    std::wstring eff_mutex;
    if (!resolve_effective_mutex(opts, local_appdata, install_dir, eff_mutex, err)) return false;
    if (is_app_running_mutex(eff_mutex, err)) return false;

    std::string canonical_url;
    bool reset_url = false;
    bool apply_url_setting = opts.has_update_url || !trim_ascii(wide_to_utf8(update_url_input)).empty();
    if (apply_url_setting) {
        if (!normalize_installer_update_url(update_url_input, canonical_url, reset_url, err)) {
            return false;
        }
    }

    std::wstring self_exe = self_exe_path();
    HANDLE exe_file = CreateFileW(
        self_exe.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (exe_file == INVALID_HANDLE_VALUE) {
        err = L"Не удалось открыть собственный файл установщика.";
        return false;
    }

    SetupTrailer trailer{};
    std::string version_str;
    bool ok = read_trailer(exe_file, trailer, version_str, err) &&
              verify_payload_sha256(exe_file, trailer, on_progress, err);
    if (!ok) {
        CloseHandle(exe_file);
        return false;
    }

    std::wstring parent_dir = dirname_w(install_dir);
    if (!ensure_dir_chain_plain(parent_dir, err)) {
        CloseHandle(exe_file);
        return false;
    }

    std::wstring pid_tick = std::to_wstring(GetCurrentProcessId()) + L"-" + std::to_wstring(GetTickCount64());
    std::wstring stage_dir = parent_dir + L"\\.skynetvs-setup-" + pid_tick + L".tmp";
    std::wstring backup_dir = parent_dir + L"\\.skynetvs-backup-" + pid_tick + L".old";

    if (!CreateDirectoryW(stage_dir.c_str(), nullptr)) {
        CloseHandle(exe_file);
        err = L"Не удалось создать временный каталог распаковки на целевом томе.";
        return false;
    }

    ok = unpack_or_verify_stream(exe_file, trailer, true, stage_dir, on_progress, err);
    if (ok) {
        ok = copy_stub_uninstaller(exe_file, trailer.stub_size, stage_dir + L"\\" + kUninstallExeName, err);
    }
    CloseHandle(exe_file);
    if (!ok) {
        remove_tree_plain(stage_dir);
        return false;
    }

    if (on_progress) on_progress(94, L"Применение установки...");

    // Atomic directory swap on the same volume with clean rollback on failure.
    bool had_existing = path_exists_w(install_dir);
    if (had_existing) {
        if (!is_dir_plain(install_dir)) {
            remove_tree_plain(stage_dir);
            err = L"Целевой путь установки не является обычным каталогом.";
            return false;
        }
        if (!MoveFileExW(install_dir.c_str(), backup_dir.c_str(), 0)) {
            remove_tree_plain(stage_dir);
            err = L"Не удалось перенести предыдущую установку (возможно, файлы заняты другим процессом).";
            return false;
        }
    }
    if (!MoveFileExW(stage_dir.c_str(), install_dir.c_str(), 0)) {
        if (had_existing) {
            MoveFileExW(backup_dir.c_str(), install_dir.c_str(), 0);
        }
        remove_tree_plain(stage_dir);
        err = L"Не удалось переключить каталог установки.";
        return false;
    }
    if (had_existing) {
        remove_tree_plain(backup_dir);
    }

    // Prepare outer profile desktop-b container (never touches foundation-*!).
    std::wstring outer_profile = local_appdata + L"\\SkynetVS-Profiles\\lab\\Default";
    std::wstring desktop_b = outer_profile + L"\\desktop-b";
    if (!ensure_dir_chain_plain(desktop_b, err)) return false;

    std::wstring src_ico = install_dir + L"\\_internal\\skynet\\ui\\skynetvs.ico";
    std::wstring dst_ico = desktop_b + L"\\skynetvs.ico";
    if (is_file_plain(src_ico)) {
        if (!copy_file_atomic(src_ico, dst_ico, err)) return false;
    }

    // Persist or clear update_endpoint.json when configured.
    std::wstring ep_json = desktop_b + L"\\update_endpoint.json";
    if (apply_url_setting) {
        if (reset_url || canonical_url.empty()) {
            if (is_file_plain(ep_json)) {
                DeleteFileW(ep_json.c_str());
            }
        } else {
            std::string body = "{\"endpoint\": \"" + canonical_url + "\"}";
            if (!write_file_atomic(ep_json, body.data(), body.size(), err)) return false;
        }
    }

    // Reconcile active.json if upgrading over an older or equal slot.
    reconcile_active_slot(local_appdata, install_dir, outer_profile, version_str);

    if (on_progress) on_progress(97, L"Настройка ярлыков и реестра Windows...");

    if (!opts.no_shortcuts) {
        std::wstring target_exe = install_dir + L"\\SkynetVS.exe";
        std::wstring icon_for_lnk = is_file_plain(dst_ico) ? dst_ico : target_exe;
        std::wstring sm_dir = resolve_start_menu_dir();
        if (!sm_dir.empty()) {
            std::wstring sm_lnk = sm_dir + L"\\" + kShortcutFileName;
            if (!create_shortcut_com(sm_lnk, target_exe, install_dir, icon_for_lnk, err)) {
                return false;
            }
        }
        if (create_desktop_shortcut) {
            std::wstring desk_dir = resolve_desktop_dir();
            if (!desk_dir.empty()) {
                std::wstring desk_lnk = desk_dir + L"\\" + kShortcutFileName;
                if (!create_shortcut_com(desk_lnk, target_exe, install_dir, icon_for_lnk, err)) {
                    return false;
                }
            }
        }
        SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, nullptr, nullptr);
    }

    if (!opts.no_registry) {
        std::wstring icon_for_reg = is_file_plain(dst_ico) ? dst_ico : (install_dir + L"\\SkynetVS.exe");
        if (!write_uninstall_registry(install_dir, icon_for_reg, version_str, trailer.unpacked_bytes, err)) {
            return false;
        }
    }

    if (on_progress) on_progress(100, L"Установка SkynetVS Desktop Lab завершена!");

    if (launch_after && !opts.no_launch && !opts.silent) {
        std::wstring app_exe = install_dir + L"\\SkynetVS.exe";
        ShellExecuteW(nullptr, L"open", app_exe.c_str(), nullptr, install_dir.c_str(), SW_SHOWNORMAL);
    }
    return true;
}

static bool perform_uninstall(const Options& opts, std::wstring& err) {
    ComScope com_scope;
    std::wstring self_exe = full_path_w(self_exe_path());
    std::wstring local_appdata = get_env_w(L"LOCALAPPDATA");
    std::wstring install_dir;
    if (opts.has_install_dir) {
        install_dir = strip_trailing_sep(full_path_w(opts.install_dir));
    } else if (normcase_w(basename_w(self_exe)) == normcase_w(kUninstallExeName)) {
        install_dir = dirname_w(self_exe);
    } else if (!local_appdata.empty()) {
        install_dir = strip_trailing_sep(full_path_w(local_appdata)) + L"\\" + kDefaultInstallFolder;
    } else {
        err = L"Не удалось определить каталог установки для удаления.";
        return false;
    }

    std::wstring eff_mutex;
    if (!resolve_effective_mutex(opts, local_appdata, install_dir, eff_mutex, err)) return false;
    if (is_app_running_mutex(eff_mutex, err)) return false;

    if (!check_no_reparse_ancestors(install_dir, err) || install_dir.size() <= 3) {
        err = L"Недопустимый каталог удаления.";
        return false;
    }
    if (!local_appdata.empty() &&
        normcase_w(install_dir) == normcase_w(full_path_w(local_appdata))) {
        err = L"Отказ: каталог удаления совпадает с корнем LOCALAPPDATA.";
        return false;
    }
    if (!is_dir_plain(install_dir)) {
        err = L"Каталог установки не найден: " + install_dir;
        return false;
    }

    // Call SkynetVS.exe --msi-cleanup when installed in standard %LOCALAPPDATA%\SkynetVS Desktop Lab
    // (skip when --mutex-name is active in isolated tests so we never collide with a live Desktop session).
    std::wstring app_exe = install_dir + L"\\SkynetVS.exe";
    if (!opts.has_mutex_name && !local_appdata.empty() && is_file_plain(app_exe)) {
        std::wstring std_exe = normcase_w(full_path_w(
            strip_trailing_sep(local_appdata) + L"\\" + kDefaultInstallFolder + L"\\SkynetVS.exe"));
        if (normcase_w(full_path_w(app_exe)) == std_exe) {
            std::wstring cmd = L"\"" + app_exe + L"\" --msi-cleanup";
            STARTUPINFOW si{};
            si.cb = sizeof(si);
            PROCESS_INFORMATION pi{};
            if (CreateProcessW(
                    app_exe.c_str(), cmd.data(), nullptr, nullptr, FALSE,
                    CREATE_NO_WINDOW, nullptr, install_dir.c_str(), &si, &pi)) {
                if (WaitForSingleObject(pi.hProcess, 30000) == WAIT_TIMEOUT) {
                    TerminateProcess(pi.hProcess, 1);
                    WaitForSingleObject(pi.hProcess, 5000);
                }
                CloseHandle(pi.hThread);
                CloseHandle(pi.hProcess);
            }
        }
    } else if (opts.has_mutex_name && !local_appdata.empty()) {
        std::wstring pkg_root = strip_trailing_sep(full_path_w(local_appdata)) + L"\\SkynetVS-Packages\\lab";
        std::string marker;
        std::wstring dummy_err;
        if (check_no_reparse_ancestors(pkg_root, dummy_err) &&
            read_small_text_file(pkg_root + L"\\.skynetvs-package-store", 128, marker) &&
            marker == "SkynetVS Desktop packages v2 lab") {
            remove_tree_plain(pkg_root);
        }
    }

    std::wstring desk_dir = resolve_desktop_dir();
    if (!desk_dir.empty()) {
        remove_shortcut_if_target_in(desk_dir + L"\\" + kShortcutFileName, install_dir);
    }
    std::wstring sm_dir = resolve_start_menu_dir();
    if (!sm_dir.empty()) {
        remove_shortcut_if_target_in(sm_dir + L"\\" + kShortcutFileName, install_dir);
    }
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, nullptr, nullptr);

    if (!opts.no_registry) {
        delete_uninstall_registry();
    }

    std::wstring self_norm = normcase_w(self_exe);
    std::wstring dir_prefix = normcase_w(install_dir) + L"\\";
    bool self_inside = self_norm.size() > dir_prefix.size() &&
                       self_norm.compare(0, dir_prefix.size(), dir_prefix) == 0;

    if (!remove_tree_plain(install_dir, self_inside ? self_norm : L"")) {
        err = L"Не удалось полностью удалить файлы программы из " + install_dir;
        return false;
    }

    if (self_inside) {
        // Rename running uninstaller out of install_dir so install_dir can be removed synchronously.
        std::wstring moved_name = L".skynetvs-removed-" + std::to_wstring(GetCurrentProcessId()) +
                                  L"-" + std::to_wstring(GetTickCount64()) + L".exe";
        bool moved = false;
        std::wstring temp_dir = get_env_w(L"TEMP");
        if (!temp_dir.empty() && is_dir_plain(temp_dir)) {
            std::wstring target = strip_trailing_sep(full_path_w(temp_dir)) + L"\\" + moved_name;
            if (MoveFileExW(self_exe.c_str(), target.c_str(), MOVEFILE_REPLACE_EXISTING)) {
                moved = true;
            }
        }
        if (!moved) {
            std::wstring fallback = dirname_w(install_dir) + L"\\" + moved_name;
            if (MoveFileExW(self_exe.c_str(), fallback.c_str(), MOVEFILE_REPLACE_EXISTING)) {
                moved = true;
            }
        }
        if (moved) {
            remove_dir_retry(install_dir);
        }
    }
    return true;
}

static bool parse_cli(Options& opts, std::wstring& err) {
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return true;
    bool ok = true;
    for (int i = 1; i < argc; ++i) {
        std::wstring arg = argv[i];
        if (arg == L"--verify-payload") {
            opts.verify_payload = true;
        } else if (arg == L"--silent") {
            opts.silent = true;
        } else if (arg == L"--uninstall") {
            opts.uninstall = true;
        } else if (arg == L"--no-shortcuts") {
            opts.no_shortcuts = true;
        } else if (arg == L"--no-registry") {
            opts.no_registry = true;
        } else if (arg == L"--no-launch") {
            opts.no_launch = true;
        } else if (arg == L"--install-dir") {
            if (i + 1 >= argc) {
                err = L"Не указан путь после --install-dir.";
                ok = false;
                break;
            }
            opts.has_install_dir = true;
            opts.install_dir = argv[++i];
        } else if (arg == L"--update-url") {
            if (i + 1 >= argc) {
                err = L"Не указан адрес после --update-url.";
                ok = false;
                break;
            }
            opts.has_update_url = true;
            opts.update_url = argv[++i];
        } else if (arg == L"--mutex-name") {
            if (i + 1 >= argc) {
                err = L"Не указано имя мьютекса после --mutex-name.";
                ok = false;
                break;
            }
            opts.has_mutex_name = true;
            opts.mutex_name = argv[++i];
        } else {
            err = L"Неизвестный параметр командной строки: " + arg;
            ok = false;
            break;
        }
    }
    LocalFree(argv);
    return ok;
}

// ---------------------------------------------------------------------------
// Branded Dark Win32 Installer GUI (#0b131e background, #26b8a0 teal accent)
// ---------------------------------------------------------------------------

constexpr COLORREF kColBg = RGB(11, 19, 30);
constexpr COLORREF kColCard = RGB(17, 27, 39);
constexpr COLORREF kColEditBg = RGB(10, 17, 26);
constexpr COLORREF kColBorder = RGB(48, 86, 92);
constexpr COLORREF kColText = RGB(234, 244, 242);
constexpr COLORREF kColMuted = RGB(143, 176, 172);
constexpr COLORREF kColAccent = RGB(38, 184, 160);
constexpr COLORREF kColAccentHover = RGB(56, 208, 182);
constexpr COLORREF kColDarkBtnText = RGB(8, 22, 26);
constexpr COLORREF kColSecondaryBtn = RGB(24, 39, 56);
constexpr COLORREF kColError = RGB(242, 134, 126);

constexpr int kIdUrlEdit = 1001;
constexpr int kIdChkDesktop = 1002;
constexpr int kIdChkLaunch = 1003;
constexpr int kIdBtnInstall = 1004;
constexpr int kIdBtnCancel = 1005;

struct GuiState {
    Options opts;
    std::wstring version_w;
    std::wstring target_dir_w;
    std::wstring initial_url_w;
    std::wstring status_text = L"Готово к установке. Профиль и настройки пользователя сохраняются.";
    bool status_error = false;
    bool chk_desktop = true;
    bool chk_launch = true;
    int progress = 0;
    bool running = false;
    bool finished = false;
    bool succeeded = false;
    int dpi = 96;

    HFONT font_title = nullptr;
    HFONT font_body = nullptr;
    HFONT font_small = nullptr;
    HFONT font_bold = nullptr;
    HBRUSH br_bg = nullptr;
    HBRUSH br_card = nullptr;
    HBRUSH br_edit = nullptr;
    HICON hicon = nullptr;

    HWND hEditUrl = nullptr;
    HWND hChkDesktop = nullptr;
    HWND hChkLaunch = nullptr;
    HWND hBtnInstall = nullptr;
    HWND hBtnCancel = nullptr;
    RECT rcEditFrame{};
    RECT rcProgress{};
    std::thread worker;
};

static int scale_px(int px, int dpi) {
    return MulDiv(px, dpi, 96);
}

static int get_window_dpi(HWND hwnd) {
    UINT d = 96;
    HMODULE u32 = GetModuleHandleW(L"user32.dll");
    if (u32) {
        using GetDpiFn = UINT(WINAPI*)(HWND);
        auto fn = reinterpret_cast<GetDpiFn>(GetProcAddress(u32, "GetDpiForWindow"));
        if (fn) d = fn(hwnd);
    }
    return static_cast<int>(d ? d : 96);
}

static void adjust_window_rect_dpi(RECT* wr, DWORD style, DWORD ex_style, int dpi) {
    HMODULE u32 = GetModuleHandleW(L"user32.dll");
    if (u32) {
        using AdjustDpiFn = BOOL(WINAPI*)(LPRECT, DWORD, BOOL, DWORD, UINT);
        auto fn = reinterpret_cast<AdjustDpiFn>(GetProcAddress(u32, "AdjustWindowRectExForDpi"));
        if (fn && fn(wr, style, FALSE, ex_style, static_cast<UINT>(dpi))) {
            return;
        }
    }
    AdjustWindowRectEx(wr, style, FALSE, ex_style);
}

static void recreate_fonts_and_layout(HWND hwnd, GuiState* st, int dpi) {
    if (!st) return;
    st->dpi = (dpi > 0) ? dpi : 96;

    if (st->font_title) DeleteObject(st->font_title);
    if (st->font_body) DeleteObject(st->font_body);
    if (st->font_small) DeleteObject(st->font_small);
    if (st->font_bold) DeleteObject(st->font_bold);

    auto make_font = [&](int pt, int weight) -> HFONT {
        return CreateFontW(
            -MulDiv(pt, st->dpi, 72), 0, 0, 0, weight, FALSE, FALSE, FALSE,
            DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY,
            DEFAULT_PITCH | FF_SWISS, L"Segoe UI");
    };
    st->font_title = make_font(14, FW_SEMIBOLD);
    st->font_body = make_font(9, FW_NORMAL);
    st->font_small = make_font(8, FW_NORMAL);
    st->font_bold = make_font(9, FW_SEMIBOLD);

    auto S = [&](int v) { return scale_px(v, st->dpi); };
    st->rcEditFrame = {S(28), S(156), S(512), S(190)};
    int pad = S(6);
    if (st->hEditUrl) {
        MoveWindow(
            st->hEditUrl,
            st->rcEditFrame.left + pad,
            st->rcEditFrame.top + pad,
            (st->rcEditFrame.right - st->rcEditFrame.left) - pad * 2,
            (st->rcEditFrame.bottom - st->rcEditFrame.top) - pad * 2,
            TRUE);
        SendMessageW(st->hEditUrl, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_body), TRUE);
    }
    if (st->hChkDesktop) {
        MoveWindow(st->hChkDesktop, S(28), S(198), S(484), S(24), TRUE);
        SendMessageW(st->hChkDesktop, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_body), TRUE);
    }
    if (st->hChkLaunch) {
        MoveWindow(st->hChkLaunch, S(28), S(226), S(484), S(24), TRUE);
        SendMessageW(st->hChkLaunch, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_body), TRUE);
    }
    st->rcProgress = {S(28), S(262), S(512), S(284)};
    if (st->hBtnInstall) {
        MoveWindow(st->hBtnInstall, S(276), S(326), S(136), S(34), TRUE);
        SendMessageW(st->hBtnInstall, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_bold), TRUE);
    }
    if (st->hBtnCancel) {
        MoveWindow(st->hBtnCancel, S(422), S(326), S(90), S(34), TRUE);
        SendMessageW(st->hBtnCancel, WM_SETFONT, reinterpret_cast<WPARAM>(st->font_body), TRUE);
    }
    (void)hwnd;
}

static void enable_dark_titlebar(HWND hwnd) {
    HMODULE dwm = LoadLibraryW(L"dwmapi.dll");
    if (!dwm) return;
    using DwmSetAttrFn = HRESULT(WINAPI*)(HWND, DWORD, LPCVOID, DWORD);
    auto fn = reinterpret_cast<DwmSetAttrFn>(GetProcAddress(dwm, "DwmSetWindowAttribute"));
    if (fn) {
        BOOL dark = TRUE;
        fn(hwnd, 20, &dark, sizeof(dark));
    }
    FreeLibrary(dwm);
}

static LRESULT CALLBACK setup_wnd_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    auto* st = reinterpret_cast<GuiState*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    switch (msg) {
        case WM_NCCREATE: {
            auto* cs = reinterpret_cast<CREATESTRUCTW*>(lp);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
            return DefWindowProcW(hwnd, msg, wp, lp);
        }
        case WM_CREATE: {
            enable_dark_titlebar(hwnd);
            if (!st) return 0;
            st->dpi = get_window_dpi(hwnd);
            st->br_bg = CreateSolidBrush(kColBg);
            st->br_card = CreateSolidBrush(kColCard);
            st->br_edit = CreateSolidBrush(kColEditBg);
            st->hicon = LoadIconW(GetModuleHandleW(nullptr), MAKEINTRESOURCEW(1));
            st->chk_desktop = !st->opts.no_shortcuts;
            st->chk_launch = !st->opts.no_launch;

            st->hEditUrl = CreateWindowExW(
                0, L"EDIT", st->initial_url_w.c_str(),
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | ES_AUTOHSCROLL,
                0, 0, 10, 10, hwnd,
                reinterpret_cast<HMENU>(static_cast<INT_PTR>(kIdUrlEdit)), nullptr, nullptr);
            SendMessageW(
                st->hEditUrl, EM_SETCUEBANNER, TRUE,
                reinterpret_cast<LPARAM>(L"https://<туннель>.devtunnels.ms (или оставьте пустым)"));

            st->hChkDesktop = CreateWindowExW(
                0, L"BUTTON", L"Создать ярлык на Рабочем столе",
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                0, 0, 10, 10, hwnd,
                reinterpret_cast<HMENU>(static_cast<INT_PTR>(kIdChkDesktop)), nullptr, nullptr);

            st->hChkLaunch = CreateWindowExW(
                0, L"BUTTON", L"Запустить SkynetVS после установки",
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                0, 0, 10, 10, hwnd,
                reinterpret_cast<HMENU>(static_cast<INT_PTR>(kIdChkLaunch)), nullptr, nullptr);

            st->hBtnInstall = CreateWindowExW(
                0, L"BUTTON", L"Установить",
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                0, 0, 10, 10, hwnd,
                reinterpret_cast<HMENU>(static_cast<INT_PTR>(kIdBtnInstall)), nullptr, nullptr);

            st->hBtnCancel = CreateWindowExW(
                0, L"BUTTON", L"Отмена",
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                0, 0, 10, 10, hwnd,
                reinterpret_cast<HMENU>(static_cast<INT_PTR>(kIdBtnCancel)), nullptr, nullptr);

            recreate_fonts_and_layout(hwnd, st, st->dpi);

            DWORD cur_style = static_cast<DWORD>(GetWindowLongW(hwnd, GWL_STYLE));
            DWORD cur_ex = static_cast<DWORD>(GetWindowLongW(hwnd, GWL_EXSTYLE));
            RECT wr = {0, 0, scale_px(540, st->dpi), scale_px(380, st->dpi)};
            adjust_window_rect_dpi(&wr, cur_style, cur_ex, st->dpi);
            SetWindowPos(
                hwnd, nullptr, 0, 0, wr.right - wr.left, wr.bottom - wr.top,
                SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
            return 0;
        }
        case WM_DPICHANGED: {
            if (!st) break;
            int new_dpi = static_cast<int>(HIWORD(wp));
            recreate_fonts_and_layout(hwnd, st, new_dpi);
            auto* suggested = reinterpret_cast<const RECT*>(lp);
            if (suggested) {
                SetWindowPos(
                    hwnd, nullptr,
                    suggested->left, suggested->top,
                    suggested->right - suggested->left,
                    suggested->bottom - suggested->top,
                    SWP_NOZORDER | SWP_NOACTIVATE);
            }
            InvalidateRect(hwnd, nullptr, TRUE);
            return 0;
        }
        case WM_SETCURSOR: {
            if (st && !st->running) {
                HWND target = reinterpret_cast<HWND>(wp);
                if (target == st->hChkDesktop || target == st->hChkLaunch ||
                    target == st->hBtnInstall || target == st->hBtnCancel) {
                    if (IsWindowEnabled(target)) {
                        SetCursor(LoadCursorW(nullptr, IDC_HAND));
                        return TRUE;
                    }
                }
            }
            break;
        }
        case WM_CTLCOLORSTATIC:
        case WM_CTLCOLORBTN: {
            if (!st) break;
            HDC hdc = reinterpret_cast<HDC>(wp);
            HWND ctl = reinterpret_cast<HWND>(lp);
            if (ctl == st->hEditUrl) {
                SetTextColor(hdc, kColMuted);
                SetBkColor(hdc, kColEditBg);
                return reinterpret_cast<LRESULT>(st->br_edit);
            }
            SetTextColor(hdc, kColText);
            SetBkColor(hdc, kColBg);
            return reinterpret_cast<LRESULT>(st->br_bg);
        }
        case WM_CTLCOLOREDIT: {
            if (!st) break;
            HDC hdc = reinterpret_cast<HDC>(wp);
            SetTextColor(hdc, kColText);
            SetBkColor(hdc, kColEditBg);
            return reinterpret_cast<LRESULT>(st->br_edit);
        }
        case WM_DRAWITEM: {
            if (!st) break;
            auto* dis = reinterpret_cast<DRAWITEMSTRUCT*>(lp);
            auto S = [&](int v) { return scale_px(v, st->dpi); };

            if (dis->CtlID == kIdChkDesktop || dis->CtlID == kIdChkLaunch) {
                FillRect(dis->hDC, &dis->rcItem, st->br_bg);
                bool checked = (dis->CtlID == kIdChkDesktop) ? st->chk_desktop : st->chk_launch;
                bool disabled = (dis->itemState & ODS_DISABLED) != 0;

                int box = S(18);
                int bx = dis->rcItem.left + S(1);
                int by = dis->rcItem.top + ((dis->rcItem.bottom - dis->rcItem.top) - box) / 2;

                COLORREF box_fill = checked ? (disabled ? RGB(34, 78, 72) : kColAccent) : kColEditBg;
                COLORREF box_border = checked ? (disabled ? kColBorder : kColAccentHover) : kColBorder;
                HBRUSH bbr = CreateSolidBrush(box_fill);
                HPEN bpen = CreatePen(PS_SOLID, 1, box_border);
                HGDIOBJ obr = SelectObject(dis->hDC, bbr);
                HGDIOBJ opn = SelectObject(dis->hDC, bpen);
                RoundRect(dis->hDC, bx, by, bx + box, by + box, S(4), S(4));
                SelectObject(dis->hDC, obr);
                SelectObject(dis->hDC, opn);
                DeleteObject(bbr);
                DeleteObject(bpen);

                if (checked) {
                    LOGBRUSH lb{};
                    lb.lbStyle = BS_SOLID;
                    lb.lbColor = disabled ? kColMuted : RGB(244, 252, 250);
                    int pw = std::max(2, S(2));
                    HPEN cpen = ExtCreatePen(
                        PS_GEOMETRIC | PS_SOLID | PS_ENDCAP_ROUND | PS_JOIN_ROUND,
                        static_cast<DWORD>(pw), &lb, 0, nullptr);
                    if (cpen) {
                        HGDIOBJ old_cp = SelectObject(dis->hDC, cpen);
                        POINT pts[3] = {
                            {bx + MulDiv(box, 24, 100), by + MulDiv(box, 52, 100)},
                            {bx + MulDiv(box, 43, 100), by + MulDiv(box, 72, 100)},
                            {bx + MulDiv(box, 77, 100), by + MulDiv(box, 30, 100)},
                        };
                        Polyline(dis->hDC, pts, 3);
                        SelectObject(dis->hDC, old_cp);
                        DeleteObject(cpen);
                    }
                }

                wchar_t caption[128]{};
                GetWindowTextW(dis->hwndItem, caption, 128);
                RECT rc_lbl = {
                    bx + box + S(10),
                    dis->rcItem.top,
                    dis->rcItem.right - S(2),
                    dis->rcItem.bottom};
                SetBkMode(dis->hDC, TRANSPARENT);
                SetTextColor(dis->hDC, disabled ? kColMuted : kColText);
                HGDIOBJ old_f = SelectObject(dis->hDC, st->font_body);
                DrawTextW(dis->hDC, caption, -1, &rc_lbl, DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS);
                SelectObject(dis->hDC, old_f);

                if ((dis->itemState & ODS_FOCUS) != 0 && (dis->itemState & ODS_NOFOCUSRECT) == 0) {
                    HPEN fpen = CreatePen(PS_DOT, 1, kColBorder);
                    HGDIOBJ ofp = SelectObject(dis->hDC, fpen);
                    HGDIOBJ ofb = SelectObject(dis->hDC, GetStockObject(NULL_BRUSH));
                    Rectangle(
                        dis->hDC,
                        dis->rcItem.left, dis->rcItem.top,
                        dis->rcItem.right, dis->rcItem.bottom);
                    SelectObject(dis->hDC, ofp);
                    SelectObject(dis->hDC, ofb);
                    DeleteObject(fpen);
                }
                return TRUE;
            }

            FillRect(dis->hDC, &dis->rcItem, st->br_bg);
            bool primary = (dis->CtlID == kIdBtnInstall);
            bool disabled = (dis->itemState & ODS_DISABLED) != 0;
            bool pressed = (dis->itemState & ODS_SELECTED) != 0;
            COLORREF fill = primary
                                ? (disabled ? RGB(34, 78, 72) : (pressed ? RGB(30, 152, 132) : kColAccent))
                                : (pressed ? RGB(32, 52, 74) : kColSecondaryBtn);
            COLORREF fg = primary ? (disabled ? kColMuted : kColDarkBtnText) : kColText;
            HBRUSH br = CreateSolidBrush(fill);
            HPEN pen = CreatePen(PS_SOLID, 1, primary ? kColAccentHover : kColBorder);
            HGDIOBJ old_br = SelectObject(dis->hDC, br);
            HGDIOBJ old_pen = SelectObject(dis->hDC, pen);
            RoundRect(
                dis->hDC, dis->rcItem.left, dis->rcItem.top,
                dis->rcItem.right, dis->rcItem.bottom, S(8), S(8));
            SelectObject(dis->hDC, old_br);
            SelectObject(dis->hDC, old_pen);
            DeleteObject(br);
            DeleteObject(pen);

            wchar_t caption[128]{};
            GetWindowTextW(dis->hwndItem, caption, 128);
            SetBkMode(dis->hDC, TRANSPARENT);
            SetTextColor(dis->hDC, fg);
            HGDIOBJ old_f = SelectObject(dis->hDC, primary ? st->font_bold : st->font_body);
            DrawTextW(dis->hDC, caption, -1, &dis->rcItem, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            SelectObject(dis->hDC, old_f);
            return TRUE;
        }
        case WM_PAINT: {
            if (!st) break;
            PAINTSTRUCT ps{};
            HDC hdc = BeginPaint(hwnd, &ps);
            RECT rc{};
            GetClientRect(hwnd, &rc);
            FillRect(hdc, &rc, st->br_bg);
            auto S = [&](int v) { return scale_px(v, st->dpi); };

            if (st->hicon) {
                DrawIconEx(hdc, S(28), S(20), st->hicon, S(42), S(42), 0, nullptr, DI_NORMAL);
            }
            SetBkMode(hdc, TRANSPARENT);
            HGDIOBJ old_f = SelectObject(hdc, st->font_title);
            SetTextColor(hdc, kColText);
            RECT rc_title = {S(82), S(20), S(512), S(46)};
            DrawTextW(hdc, L"SkynetVS Desktop Lab", -1, &rc_title, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);

            SelectObject(hdc, st->font_small);
            SetTextColor(hdc, kColAccent);
            std::wstring sub = L"Версия " + st->version_w + L"  ·  Нативный установщик Windows x64";
            RECT rc_sub = {S(82), S(46), S(512), S(66)};
            DrawTextW(hdc, sub.c_str(), -1, &rc_sub, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);

            HPEN div_pen = CreatePen(PS_SOLID, 1, kColBorder);
            HGDIOBJ old_p = SelectObject(hdc, div_pen);
            MoveToEx(hdc, S(28), S(76), nullptr);
            LineTo(hdc, S(512), S(76));
            SelectObject(hdc, old_p);
            DeleteObject(div_pen);

            SelectObject(hdc, st->font_small);
            SetTextColor(hdc, kColMuted);
            RECT rc_dir_cap = {S(28), S(88), S(512), S(106)};
            DrawTextW(hdc, L"Папка установки:", -1, &rc_dir_cap, DT_LEFT | DT_SINGLELINE);

            SelectObject(hdc, st->font_body);
            SetTextColor(hdc, kColText);
            RECT rc_dir_val = {S(28), S(106), S(512), S(128)};
            DrawTextW(hdc, st->target_dir_w.c_str(), -1, &rc_dir_val, DT_LEFT | DT_SINGLELINE | DT_PATH_ELLIPSIS);

            SelectObject(hdc, st->font_small);
            SetTextColor(hdc, kColMuted);
            RECT rc_url_cap = {S(28), S(136), S(512), S(154)};
            DrawTextW(
                hdc, L"HTTPS-источник обновлений (необязательно, например devtunnel):", -1,
                &rc_url_cap, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);

            // Dark rounded frame around URL edit control (replaces legacy white WS_EX_CLIENTEDGE)
            {
                HBRUSH ebg = CreateSolidBrush(kColEditBg);
                HPEN epen = CreatePen(PS_SOLID, 1, kColBorder);
                HGDIOBJ obr = SelectObject(hdc, ebg);
                HGDIOBJ opn = SelectObject(hdc, epen);
                RoundRect(
                    hdc,
                    st->rcEditFrame.left, st->rcEditFrame.top,
                    st->rcEditFrame.right, st->rcEditFrame.bottom,
                    S(6), S(6));
                SelectObject(hdc, obr);
                SelectObject(hdc, opn);
                DeleteObject(ebg);
                DeleteObject(epen);
            }

            // Progress bar
            HBRUSH pbg = CreateSolidBrush(kColEditBg);
            HPEN ppen = CreatePen(PS_SOLID, 1, kColBorder);
            HGDIOBJ obr = SelectObject(hdc, pbg);
            HGDIOBJ opn = SelectObject(hdc, ppen);
            RoundRect(hdc, st->rcProgress.left, st->rcProgress.top, st->rcProgress.right, st->rcProgress.bottom, S(6), S(6));
            SelectObject(hdc, obr);
            SelectObject(hdc, opn);
            DeleteObject(pbg);
            DeleteObject(ppen);

            int fill_w = ((st->rcProgress.right - st->rcProgress.left - 2) * std::clamp(st->progress, 0, 100)) / 100;
            if (fill_w > 0) {
                HBRUSH pfill = CreateSolidBrush(kColAccent);
                RECT rfill = {
                    st->rcProgress.left + 1, st->rcProgress.top + 1,
                    st->rcProgress.left + 1 + fill_w, st->rcProgress.bottom - 1};
                FillRect(hdc, &rfill, pfill);
                DeleteObject(pfill);
            }
            std::wstring pct_txt = std::to_wstring(std::clamp(st->progress, 0, 100)) + L"%";
            SelectObject(hdc, st->font_small);
            SetTextColor(hdc, kColText);
            DrawTextW(hdc, pct_txt.c_str(), -1, &st->rcProgress, DT_CENTER | DT_VCENTER | DT_SINGLELINE);

            // Status line
            SelectObject(hdc, st->font_small);
            SetTextColor(hdc, st->status_error ? kColError : kColMuted);
            RECT rc_stat = {S(28), S(292), S(512), S(320)};
            DrawTextW(hdc, st->status_text.c_str(), -1, &rc_stat, DT_LEFT | DT_WORDBREAK | DT_END_ELLIPSIS);

            SelectObject(hdc, old_f);
            EndPaint(hwnd, &ps);
            return 0;
        }
        case WM_COMMAND: {
            if (!st) break;
            int id = LOWORD(wp);
            if ((id == kIdChkDesktop || id == kIdChkLaunch) && HIWORD(wp) == BN_CLICKED) {
                if (!st->running) {
                    if (id == kIdChkDesktop) {
                        st->chk_desktop = !st->chk_desktop;
                        InvalidateRect(st->hChkDesktop, nullptr, TRUE);
                    } else {
                        st->chk_launch = !st->chk_launch;
                        InvalidateRect(st->hChkLaunch, nullptr, TRUE);
                    }
                }
                return 0;
            }
            if (id == kIdBtnCancel) {
                if (!st->running) DestroyWindow(hwnd);
                return 0;
            }
            if (id == kIdBtnInstall) {
                if (st->finished && st->succeeded) {
                    DestroyWindow(hwnd);
                    return 0;
                }
                if (st->running) return 0;

                int ulen = GetWindowTextLengthW(st->hEditUrl);
                std::wstring url_val(static_cast<size_t>(ulen + 1), L'\0');
                GetWindowTextW(st->hEditUrl, url_val.data(), ulen + 1);
                url_val.resize(static_cast<size_t>(ulen));

                bool mk_desk = st->chk_desktop;
                bool do_launch = st->chk_launch;

                st->running = true;
                st->status_error = false;
                st->progress = 0;
                st->status_text = L"Подготовка установки...";
                EnableWindow(st->hBtnInstall, FALSE);
                EnableWindow(st->hBtnCancel, FALSE);
                EnableWindow(st->hEditUrl, FALSE);
                EnableWindow(st->hChkDesktop, FALSE);
                EnableWindow(st->hChkLaunch, FALSE);
                InvalidateRect(hwnd, nullptr, TRUE);

                Options run_opts = st->opts;
                if (!trim_ascii(wide_to_utf8(url_val)).empty() || !st->initial_url_w.empty()) {
                    run_opts.has_update_url = true;
                }
                if (st->worker.joinable()) st->worker.join();
                st->worker = std::thread([hwnd, st, run_opts, mk_desk, do_launch, url_val]() {
                    std::wstring err;
                    auto cb = [hwnd](int pct, const std::wstring& msg) {
                        auto* copy = new std::wstring(msg);
                        PostMessageW(hwnd, WM_APP_PROGRESS, static_cast<WPARAM>(pct), reinterpret_cast<LPARAM>(copy));
                    };
                    bool ok = perform_install(run_opts, mk_desk, do_launch, url_val, cb, err);
                    auto* done_msg = new std::wstring(ok ? L"Установка успешно завершена!" : err);
                    PostMessageW(hwnd, WM_APP_DONE, ok ? 1 : 0, reinterpret_cast<LPARAM>(done_msg));
                });
                return 0;
            }
            break;
        }
        case WM_APP_PROGRESS: {
            if (!st) break;
            auto* msg_ptr = reinterpret_cast<std::wstring*>(lp);
            st->progress = static_cast<int>(wp);
            if (msg_ptr) {
                st->status_text = *msg_ptr;
                delete msg_ptr;
            }
            InvalidateRect(hwnd, nullptr, FALSE);
            return 0;
        }
        case WM_APP_DONE: {
            if (!st) break;
            auto* msg_ptr = reinterpret_cast<std::wstring*>(lp);
            if (st->worker.joinable()) st->worker.join();
            st->running = false;
            st->finished = true;
            st->succeeded = (wp != 0);
            st->status_error = !st->succeeded;
            if (msg_ptr) {
                st->status_text = *msg_ptr;
                delete msg_ptr;
            }
            if (st->succeeded) {
                st->progress = 100;
                SetWindowTextW(st->hBtnInstall, L"Готово");
                SetWindowTextW(st->hBtnCancel, L"Закрыть");
                EnableWindow(st->hBtnInstall, TRUE);
                EnableWindow(st->hBtnCancel, TRUE);
            } else {
                EnableWindow(st->hBtnInstall, TRUE);
                EnableWindow(st->hBtnCancel, TRUE);
                EnableWindow(st->hEditUrl, TRUE);
                EnableWindow(st->hChkDesktop, TRUE);
                EnableWindow(st->hChkLaunch, TRUE);
            }
            InvalidateRect(hwnd, nullptr, TRUE);
            return 0;
        }
        case WM_CLOSE: {
            if (st && st->running) return 0;
            DestroyWindow(hwnd);
            return 0;
        }
        case WM_DESTROY: {
            if (st) {
                if (st->worker.joinable()) st->worker.join();
                if (st->font_title) DeleteObject(st->font_title);
                if (st->font_body) DeleteObject(st->font_body);
                if (st->font_small) DeleteObject(st->font_small);
                if (st->font_bold) DeleteObject(st->font_bold);
                if (st->br_bg) DeleteObject(st->br_bg);
                if (st->br_card) DeleteObject(st->br_card);
                if (st->br_edit) DeleteObject(st->br_edit);
            }
            PostQuitMessage(0);
            return 0;
        }
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static int run_gui_installer(HINSTANCE hInst, const Options& opts) {
    INITCOMMONCONTROLSEX icc{sizeof(icc), ICC_STANDARD_CLASSES};
    InitCommonControlsEx(&icc);

    std::wstring self_exe = self_exe_path();
    HANDLE exe_file = CreateFileW(
        self_exe.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (exe_file == INVALID_HANDLE_VALUE) {
        MessageBoxW(nullptr, L"Не удалось открыть файл установщика.", L"SkynetVS Desktop Setup", MB_ICONERROR);
        return 3;
    }
    SetupTrailer trailer{};
    std::string ver_str;
    std::wstring err;
    bool ok = read_trailer(exe_file, trailer, ver_str, err);
    CloseHandle(exe_file);
    if (!ok) {
        MessageBoxW(nullptr, err.c_str(), L"SkynetVS Desktop Setup", MB_ICONERROR);
        return 4;
    }

    GuiState st;
    st.opts = opts;
    st.version_w = utf8_to_wide(ver_str);
    std::wstring local_appdata = get_env_w(L"LOCALAPPDATA");
    st.target_dir_w = opts.has_install_dir
                          ? strip_trailing_sep(full_path_w(opts.install_dir))
                          : (strip_trailing_sep(full_path_w(local_appdata)) + L"\\" + kDefaultInstallFolder);
    if (opts.has_update_url) {
        st.initial_url_w = opts.update_url;
    } else if (!local_appdata.empty()) {
        std::string saved_raw;
        std::string saved_ep;
        std::wstring ep_path = strip_trailing_sep(full_path_w(local_appdata)) +
                               L"\\SkynetVS-Profiles\\lab\\Default\\desktop-b\\update_endpoint.json";
        if (read_small_text_file(ep_path, 8192, saved_raw) &&
            extract_json_string_field(saved_raw, "endpoint", saved_ep)) {
            st.initial_url_w = utf8_to_wide(saved_ep);
        }
    }

    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = setup_wnd_proc;
    wc.hInstance = hInst;
    wc.hIcon = LoadIconW(hInst, MAKEINTRESOURCEW(1));
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.hbrBackground = CreateSolidBrush(kColBg);
    wc.lpszClassName = L"SkynetVSSetupWindowClass";
    RegisterClassExW(&wc);

    UINT sys_dpi = 96;
    HMODULE u32 = GetModuleHandleW(L"user32.dll");
    if (u32) {
        using GetSysDpiFn = UINT(WINAPI*)();
        auto fn = reinterpret_cast<GetSysDpiFn>(GetProcAddress(u32, "GetDpiForSystem"));
        if (fn) sys_dpi = fn();
    }
    int dpi = static_cast<int>(sys_dpi ? sys_dpi : 96);
    RECT wr = {0, 0, scale_px(540, dpi), scale_px(380, dpi)};
    DWORD style = WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_CLIPCHILDREN;
    adjust_window_rect_dpi(&wr, style, 0, dpi);
    int win_w = wr.right - wr.left;
    int win_h = wr.bottom - wr.top;
    RECT wa{};
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &wa, 0);
    int x = wa.left + ((wa.right - wa.left) - win_w) / 2;
    int y = wa.top + ((wa.bottom - wa.top) - win_h) / 2;

    HWND hwnd = CreateWindowExW(
        0, wc.lpszClassName, L"Установка SkynetVS Desktop Lab",
        style, x, y, win_w, win_h, nullptr, nullptr, hInst, &st);
    if (!hwnd) return 5;
    ShowWindow(hwnd, SW_SHOWNORMAL);
    UpdateWindow(hwnd);

    MSG msg{};
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        if (!IsDialogMessageW(hwnd, &msg)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    return st.succeeded ? 0 : 1;
}

}  // namespace

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE, LPWSTR, int) {
    Options opts;
    std::wstring err;
    if (!parse_cli(opts, err)) {
        write_std_line(STD_ERROR_HANDLE, err);
        if (!opts.silent && !opts.verify_payload) {
            MessageBoxW(nullptr, err.c_str(), L"SkynetVS Desktop Setup", MB_ICONERROR);
        }
        return 2;
    }

    if (opts.verify_payload) {
        std::wstring self_exe = self_exe_path();
        HANDLE exe_file = CreateFileW(
            self_exe.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
        if (exe_file == INVALID_HANDLE_VALUE) {
            write_std_line(STD_ERROR_HANDLE, L"VERIFY_FAIL: cannot open installer executable");
            return 3;
        }
        SetupTrailer trailer{};
        std::string version_str;
        bool ok = read_trailer(exe_file, trailer, version_str, err) &&
                  verify_payload_sha256(exe_file, trailer, nullptr, err) &&
                  unpack_or_verify_stream(exe_file, trailer, false, L"", nullptr, err);
        CloseHandle(exe_file);
        if (!ok) {
            write_std_line(STD_ERROR_HANDLE, L"VERIFY_FAIL: " + err);
            return 4;
        }
        std::string out =
            "VERIFY_OK version=" + version_str +
            " files=" + std::to_string(trailer.file_count) +
            " payload=" + std::to_string(trailer.payload_size) +
            " unpacked=" + std::to_string(trailer.unpacked_bytes) +
            " sha256=" + hex_encode(trailer.payload_sha256, 32) + "\n";
        write_std_utf8(STD_OUTPUT_HANDLE, out);
        return 0;
    }

    if (opts.uninstall) {
        if (!opts.silent) {
            int ans = MessageBoxW(
                nullptr,
                L"Удалить программу SkynetVS Desktop Lab?\n\n"
                L"Ваш профиль, напоминания и личные настройки в SkynetVS-Profiles будут сохранены.",
                L"Удаление SkynetVS Desktop Lab",
                MB_YESNO | MB_DEFBUTTON2 | MB_ICONQUESTION);
            if (ans != IDYES) return 0;
        }
        if (!perform_uninstall(opts, err)) {
            write_std_line(STD_ERROR_HANDLE, L"UNINSTALL_FAIL: " + err);
            if (!opts.silent) {
                MessageBoxW(nullptr, err.c_str(), L"Удаление SkynetVS Desktop Lab", MB_ICONERROR);
            }
            return 10;
        }
        write_std_line(STD_OUTPUT_HANDLE, L"UNINSTALL_OK");
        if (!opts.silent) {
            MessageBoxW(
                nullptr,
                L"SkynetVS Desktop Lab удалён. Пользовательский профиль сохранён.",
                L"Удаление SkynetVS Desktop Lab",
                MB_ICONINFORMATION);
        }
        return 0;
    }

    if (opts.silent) {
        bool ok = perform_install(
            opts,
            !opts.no_shortcuts,
            false,
            opts.update_url,
            nullptr,
            err);
        if (!ok) {
            write_std_line(STD_ERROR_HANDLE, L"INSTALL_FAIL: " + err);
            return 10;
        }
        write_std_line(STD_OUTPUT_HANDLE, L"INSTALL_OK");
        return 0;
    }

    return run_gui_installer(hInst, opts);
}
