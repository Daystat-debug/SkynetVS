// Real top-level window. No activation, input capture, disk access or tray entry.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#pragma comment(lib, "user32.lib")
static unsigned requests;
static bool dirty;
static DWORD delay;

LRESULT CALLBACK WindowProc(HWND h, UINT m, WPARAM w, LPARAM l) {
    switch (m) {
    case WM_APP+1:
        dirty = w != 0;
        return 1;
    case WM_APP+2:
        return requests;
    case WM_APP+3:
        SetWindowTextW(h, w ? L"Changed session" : L"SkynetVS app check");
        return 1;
    case WM_APP+4:
        delay = w <= 1600 ? static_cast<DWORD>(w) : 0;
        return 1;
    case WM_CLOSE:
        ++requests;
        if (delay) Sleep(delay);
        delay = 0;
        if (dirty) return 0;
        DestroyWindow(h);
        return 0;
    case WM_TIMER:
        DestroyWindow(h);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(h,m,w,l);
}

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,PWSTR args,int) {
    if (*args) return 1;
    WNDCLASSW wc{};
    wc.lpszClassName = L"SkynetVS_Application_Trial";
    wc.lpfnWndProc = WindowProc;
    wc.hInstance = instance;
    if (!RegisterClassW(&wc)) return 2;
    HWND h = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE, wc.lpszClassName,
        L"SkynetVS app check", WS_POPUP, GetSystemMetrics(SM_XVIRTUALSCREEN)-128,
        GetSystemMetrics(SM_YVIRTUALSCREEN)-128, 48, 48, nullptr, nullptr, instance, nullptr);
    if (!h || !SetTimer(h,1,30000,nullptr)) return 3;
    ShowWindow(h,SW_SHOWNOACTIVATE);
    MSG msg{};
    while (GetMessageW(&msg,nullptr,0,0)>0) DispatchMessageW(&msg);
    return 0;
}
