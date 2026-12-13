// The only text sources are the two synthetic controls of this process.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#pragma comment(lib, "user32.lib")
static HWND fields[2];

static bool inactive(HWND h) {
    RECT bounds{};
    return GetWindowRect(h,&bounds) && bounds.right < GetSystemMetrics(SM_XVIRTUALSCREEN)
        && GetForegroundWindow()!=h && GetActiveWindow()!=h && !GetFocus();
}

LRESULT CALLBACK WindowProc(HWND h,UINT m,WPARAM w,LPARAM l) {
    switch (m) {
    case WM_APP+10: {
        if(w>1 || !inactive(h)) return 0;
        HWND field=fields[w];
        if(!IsWindow(field) || GetParent(field)!=h) return 0;
        wchar_t text[512]{};
        int n=GetWindowTextW(field,text,512);
        if(n>=511 || (!n && GetWindowTextLengthW(field))) return 0;
        DWORD a=0,b=0;
        SendMessageW(field,EM_GETSEL,(WPARAM)&a,(LPARAM)&b);
        printf("%lu %lu %d ",a,b,n);
        for(int i=0;i<n;++i) printf("%04x",(unsigned)text[i]);
        puts(".");
        fflush(stdout);
        return 1;
    }
    case WM_CLOSE:
    case WM_TIMER:
        DestroyWindow(h);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(h,m,w,l);
}

int main() {
    HINSTANCE instance=GetModuleHandleW(nullptr);
    if(!LoadLibraryExW(L"Msftedit.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32)) return 1;
    WNDCLASSW wc{};
    wc.lpszClassName=L"SkynetVS_Editor_Trial";
    wc.lpfnWndProc=WindowProc;
    wc.hInstance=instance;
    if(!RegisterClassW(&wc)) return 2;
    HWND h=CreateWindowExW(WS_EX_TOOLWINDOW|WS_EX_NOACTIVATE,wc.lpszClassName,
        L"SkynetVS fields",WS_POPUP,GetSystemMetrics(SM_XVIRTUALSCREEN)-2048,
        GetSystemMetrics(SM_YVIRTUALSCREEN)-1024,432,256,nullptr,nullptr,instance,nullptr);
    if(!h || !SetTimer(h,1,45000,nullptr)) return 3;
    for(int i=0;i<2;++i) {
        fields[i]=CreateWindowExW(0,i ? L"RICHEDIT50W" : L"EDIT",L"",
            WS_CHILD|WS_VISIBLE|ES_MULTILINE|ES_WANTRETURN|ES_AUTOVSCROLL,
            0,i*124,420,120,h,nullptr,instance,nullptr);
        if(!fields[i]) return 4;
    }
    if(!inactive(h)) return 5;
    ShowWindow(h,SW_SHOWNOACTIVATE);
    if(!inactive(h)) return 6;
    printf("%lu %llu %llu %llu\n",GetCurrentProcessId(),(UINT_PTR)h,
           (UINT_PTR)fields[0],(UINT_PTR)fields[1]);
    fflush(stdout);
    MSG msg{};
    while(GetMessageW(&msg,nullptr,0,0)>0) DispatchMessageW(&msg);
    return 0;
}
