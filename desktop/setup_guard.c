/* Immediate per-user Windows Installer check. No shutdown or restart of the assistant. */
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <msiquery.h>

__declspec(dllexport) UINT __stdcall CheckDesktopClosed(MSIHANDLE install) {
    WCHAR lane[16] = {0};
    DWORD size = ARRAYSIZE(lane);
    if (MsiGetPropertyW(install, L"DesktopChannel", lane, &size) != ERROR_SUCCESS)
        return ERROR_INSTALL_FAILURE;
    LPCWSTR name;
    if (lstrcmpW(lane, L"lab") == 0) name = L"Local\\SkynetVS.Desktop06.lab";
    else if (lstrcmpW(lane, L"preview") == 0) name = L"Local\\SkynetVS.Desktop06.preview";
    else return ERROR_INSTALL_FAILURE;
    HANDLE live = OpenMutexW(SYNCHRONIZE, FALSE, name);
    if (!live && GetLastError() == ERROR_FILE_NOT_FOUND) return ERROR_SUCCESS;
    if (live) CloseHandle(live);
    MSIHANDLE message = MsiCreateRecord(1);
    MsiRecordSetInteger(message, 1, 0);
    MsiRecordSetStringW(message, 0, L"Close SkynetVS using its tray menu before setup or removal.");
    MsiProcessMessage(install, INSTALLMESSAGE_ERROR, message);
    MsiCloseHandle(message);
    return ERROR_INSTALL_FAILURE;
}

#include <shlobj.h>
#include <shlwapi.h>
#pragma comment(lib, "shell32.lib")
#pragma comment(lib, "advapi32.lib")
#pragma comment(lib, "shlwapi.lib")

static BOOL within(LPCWSTR path, LPCWSTR root) {
    size_t n = lstrlenW(root);
    return n && !_wcsnicmp(path, root, n) && (path[n] == 0 || path[n] == L'\\');
}

static BOOL acceptable(MSIHANDLE h) {
    WCHAR path[MAX_PATH], current[MAX_PATH], local[MAX_PATH], canonical[MAX_PATH], lane[16];
    DWORD size = ARRAYSIZE(path);
    if (MsiGetTargetPathW(h, L"INSTALLFOLDER", path, &size) != ERROR_SUCCESS) return FALSE;
    PathRemoveBackslashW(path);
    DWORD length = GetFullPathNameW(path, ARRAYSIZE(canonical), canonical, NULL);
    if (!length || length >= ARRAYSIZE(canonical) || lstrcmpiW(path,canonical) ||
        PathIsRootW(path) || PathIsUNCW(path) || wcschr(path+2, L':')) return FALSE;
    lstrcpyW(current, path);
    do {
        DWORD flags = GetFileAttributesW(current);
        if (flags != INVALID_FILE_ATTRIBUTES && ((flags & FILE_ATTRIBUTE_REPARSE_POINT) || !(flags & FILE_ATTRIBUTE_DIRECTORY))) return FALSE;
        if (PathIsRootW(current)) break;
        if (!PathRemoveFileSpecW(current)) return FALSE;
    } while (TRUE);
    if (GetDriveTypeW(current) != DRIVE_FIXED) return FALSE;
    if (FAILED(SHGetFolderPathW(NULL,CSIDL_LOCAL_APPDATA,NULL,0,local))) return FALSE;
    size = ARRAYSIZE(lane);
    if (MsiGetPropertyW(h,L"DesktopChannel",lane,&size) != ERROR_SUCCESS) return FALSE;
    LPCWSTR reserved[] = {L"SkynetVS-Profiles", L"SkynetVS-Packages", L"SkynetVS-ReleaseSigning", L"SkynetVS-Server",
                          lstrcmpW(lane,L"lab")==0 ? L"SkynetVS Desktop Preview" : L"SkynetVS Desktop Lab"};
    for (unsigned i=0;i<ARRAYSIZE(reserved);i++) {
        if (!PathCombineW(current,local,reserved[i]) || within(path,current) || within(current,path)) return FALSE;
    }
    // A nonempty directory is admissible only when this channel already owns it.
    if (!PathFileExistsW(path) || PathIsDirectoryEmptyW(path)) return TRUE;
    WCHAR key[128]=L"Software\\SkynetVS\\DesktopInstaller\\";
    lstrcatW(key,lane);
    size=sizeof(current);
    if (RegGetValueW(HKEY_CURRENT_USER,key,L"InstallLocation",RRF_RT_REG_SZ|RRF_SUBKEY_WOW6464KEY,
                     NULL,current,&size)==ERROR_SUCCESS) {
        PathRemoveBackslashW(current);
        if (lstrcmpiW(path,current)==0) return TRUE;
    }
    size=ARRAYSIZE(current);
    if (MsiGetPropertyW(h,L"WIX_UPGRADE_DETECTED",current,&size)!=ERROR_SUCCESS || !size) return FALSE;
    return PathCombineW(current,local,lstrcmpW(lane,L"lab")==0 ? L"SkynetVS Desktop Lab":L"SkynetVS Desktop Preview")
        && !lstrcmpiW(current,path);
}

__declspec(dllexport) UINT __stdcall ValidateFolder(MSIHANDLE h) {
    if (acceptable(h)) return ERROR_SUCCESS;
    MSIHANDLE msg=MsiCreateRecord(1);
    MsiRecordSetStringW(msg,0,L"Выберите отдельную пустую папку на локальном диске или каталог текущей установки SkynetVS.");
    MsiProcessMessage(h,INSTALLMESSAGE_ERROR,msg);
    MsiCloseHandle(msg);
    return ERROR_INSTALL_FAILURE;
}
