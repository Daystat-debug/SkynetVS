// The Desktop UI owns stdin. Closing it (including a parent crash) finalizes the file.
#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <mmsystem.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <codecapi.h>
#include <wrl/client.h>
#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <filesystem>
#include <initializer_list>
#include <limits>
#include <vector>

#ifndef DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
#define DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 ((DPI_AWARENESS_CONTEXT)-4)
#endif

using Microsoft::WRL::ComPtr;
using Tick = long long;
constexpr int rate = 48000;
constexpr Tick second = 10000000;

struct Failure {
    const char* stage;
    HRESULT code;
};

static void check(HRESULT code, const char* stage) {
    if (FAILED(code)) throw Failure{stage, code};
}
#define OK(expr) check((expr), #expr)

static Tick now() {
    LARGE_INTEGER tick{}, frequency{};
    QueryPerformanceCounter(&tick);
    QueryPerformanceFrequency(&frequency);
    return Tick(double(tick.QuadPart) * second / frequency.QuadPart);
}

struct HighResTimer {
    bool active = false;
    HighResTimer() { active = (timeBeginPeriod(1) == TIMERR_NOERROR); }
    ~HighResTimer() {
        if (active) timeEndPeriod(1);
    }
    HighResTimer(const HighResTimer&) = delete;
    HighResTimer& operator=(const HighResTimer&) = delete;
};

static void enable_per_monitor_dpi_v2() {
    HMODULE user32 = GetModuleHandleW(L"user32.dll");
    if (!user32) user32 = LoadLibraryW(L"user32.dll");
    if (user32) {
        using SetDpiCtxFn = BOOL(WINAPI*)(DPI_AWARENESS_CONTEXT);
        auto fn = reinterpret_cast<SetDpiCtxFn>(
            GetProcAddress(user32, "SetProcessDpiAwarenessContext"));
        if (fn && fn(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) {
            return;
        }
    }
    SetProcessDPIAware();
}

// Timestamp samples on the same QPC clock as video. An absent loopback packet
// represents silence. A bounded ring absorbs device scheduling jitter.
struct Source {
    ComPtr<IAudioClient> client;
    ComPtr<IAudioCaptureClient> reader;
    std::vector<short> ring = std::vector<short>(rate * 2);
    Tick origin = 0;

    void open(bool loop) {
        ComPtr<IMMDeviceEnumerator> devices;
        ComPtr<IMMDevice> device;
        OK(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&devices)));
        check(
            devices->GetDefaultAudioEndpoint(loop ? eRender : eCapture, eConsole, &device),
            loop ? "playback device" : "microphone");
        OK(device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, &client));
        WAVEFORMATEX fmt{WAVE_FORMAT_PCM, 2, rate, rate * 4, 4, 16, 0};
        DWORD flags = AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;
        if (loop) flags |= AUDCLNT_STREAMFLAGS_LOOPBACK;
        OK(client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, second / 2, 0, &fmt, nullptr));
        OK(client->GetService(IID_PPV_ARGS(&reader)));
        OK(client->Start());
    }

    void drain(Tick consumed) {
        if (!reader) return;
        UINT32 n = 0;
        for (;;) {
            OK(reader->GetNextPacketSize(&n));
            if (!n) break;
            BYTE* bytes = nullptr;
            DWORD flags = 0;
            UINT64 stamp = 0;
            OK(reader->GetBuffer(&bytes, &n, &flags, nullptr, &stamp));
            Tick start = ((flags & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR
                               ? now() - Tick(n) * second / rate
                               : Tick(stamp)) -
                          origin) *
                         rate / second;
            auto data = reinterpret_cast<const short*>(bytes);
            for (UINT32 i = 0; i < n; ++i) {
                Tick pos = start + i;
                if (pos < consumed || pos >= consumed + rate) continue;
                for (int ch = 0; ch < 2; ++ch) {
                    ring[(pos % rate) * 2 + ch] =
                        (flags & AUDCLNT_BUFFERFLAGS_SILENT) ? 0 : data[2 * i + ch];
                }
            }
            OK(reader->ReleaseBuffer(n));
        }
    }

    int take(Tick frame, int ch) {
        auto& s = ring[(frame % rate) * 2 + ch];
        int value = s;
        s = 0;
        return value;
    }
};

struct DibSurface {
    HDC dc = nullptr;
    HBITMAP bmp = nullptr;
    HGDIOBJ prev = nullptr;
    void* pixels = nullptr;
    int w = 0;
    int h = 0;

    bool create(int width, int height, bool halftone = false) {
        reset();
        dc = CreateCompatibleDC(nullptr);
        if (!dc) return false;
        BITMAPINFO info{};
        auto& bh = info.bmiHeader;
        bh.biSize = sizeof(bh);
        bh.biWidth = width;
        bh.biHeight = -height;
        bh.biPlanes = 1;
        bh.biBitCount = 32;
        bh.biCompression = BI_RGB;
        bmp = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &pixels, nullptr, 0);
        if (!bmp || !pixels) {
            reset();
            return false;
        }
        prev = SelectObject(dc, bmp);
        if (!prev) {
            reset();
            return false;
        }
        if (halftone) {
            SetStretchBltMode(dc, HALFTONE);
            SetBrushOrgEx(dc, 0, 0, nullptr);
        }
        w = width;
        h = height;
        std::memset(pixels, 0, size_t(width) * size_t(height) * 4u);
        return true;
    }

    void reset() {
        if (dc && prev) SelectObject(dc, prev);
        if (bmp) DeleteObject(bmp);
        if (dc) DeleteDC(dc);
        dc = nullptr;
        bmp = nullptr;
        prev = nullptr;
        pixels = nullptr;
        w = 0;
        h = 0;
    }

    ~DibSurface() { reset(); }
    DibSurface() = default;
    DibSurface(const DibSurface&) = delete;
    DibSurface& operator=(const DibSurface&) = delete;
};

struct Screen {
    DibSurface src_dib;
    DibSurface comp_dib;
    DibSurface dst_dib;
    ComPtr<ID3D11Device> d3d_dev;
    ComPtr<ID3D11DeviceContext> d3d_ctx;
    ComPtr<IDXGIOutputDuplication> dupl;
    ComPtr<ID3D11Texture2D> staging;
    UINT staging_w = 0;
    UINT staging_h = 0;
    RECT dupl_rect{};
    bool use_dxgi = false;
    bool dxgi_eligible = false;
    bool have_dxgi_frame = false;
    bool have_any_frame = false;
    int dxgi_recreate_count = 0;
    Tick next_dxgi_retry = 0;

    int sx = 0, sy = 0, sw = 0, sh = 0;
    int width = 0, height = 0;
    bool direct_1to1 = false;
    void* pixels = nullptr;

    void reset_dxgi() {
        dupl.Reset();
        staging.Reset();
        staging_w = 0;
        staging_h = 0;
        d3d_ctx.Reset();
        d3d_dev.Reset();
        use_dxgi = false;
        have_dxgi_frame = false;
    }

    bool init_dxgi() {
        reset_dxgi();
        ComPtr<IDXGIFactory1> factory;
        if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))) || !factory) {
            return false;
        }

        const RECT target{sx, sy, sx + sw, sy + sh};
        ComPtr<IDXGIAdapter1> best_adapter;
        ComPtr<IDXGIOutput> best_output;
        DXGI_OUTPUT_DESC best_desc{};
        bool best_exact = false;
        long long best_area = std::numeric_limits<long long>::max();

        for (UINT ai = 0;; ++ai) {
            ComPtr<IDXGIAdapter1> adapter;
            HRESULT ahr = factory->EnumAdapters1(ai, &adapter);
            if (ahr == DXGI_ERROR_NOT_FOUND) break;
            if (FAILED(ahr) || !adapter) continue;

            for (UINT oi = 0;; ++oi) {
                ComPtr<IDXGIOutput> output;
                HRESULT ohr = adapter->EnumOutputs(oi, &output);
                if (ohr == DXGI_ERROR_NOT_FOUND) break;
                if (FAILED(ohr) || !output) continue;

                DXGI_OUTPUT_DESC desc{};
                if (FAILED(output->GetDesc(&desc)) || !desc.AttachedToDesktop) continue;

                // Select DXGI output only when DesktopCoordinates fully contains target (avoid half-black spans).
                const bool contains = (
                    target.left >= desc.DesktopCoordinates.left &&
                    target.top >= desc.DesktopCoordinates.top &&
                    target.right <= desc.DesktopCoordinates.right &&
                    target.bottom <= desc.DesktopCoordinates.bottom);
                if (!contains) continue;

                const long long ow = std::max<long long>(0, desc.DesktopCoordinates.right - desc.DesktopCoordinates.left);
                const long long oh = std::max<long long>(0, desc.DesktopCoordinates.bottom - desc.DesktopCoordinates.top);
                const long long area = ow * oh;
                if (area <= 0) continue;

                const bool exact = (
                    desc.DesktopCoordinates.left == target.left &&
                    desc.DesktopCoordinates.top == target.top &&
                    desc.DesktopCoordinates.right == target.right &&
                    desc.DesktopCoordinates.bottom == target.bottom);
                if ((exact && !best_exact) || (exact == best_exact && area < best_area)) {
                    best_adapter = adapter;
                    best_output = output;
                    best_desc = desc;
                    best_exact = exact;
                    best_area = area;
                }
            }
        }

        if (!best_adapter || !best_output) {
            return false;
        }
        dxgi_eligible = true;

        ComPtr<IDXGIOutput1> output1;
        if (FAILED(best_output.As(&output1)) || !output1) {
            return false;
        }

        static constexpr D3D_FEATURE_LEVEL levels[] = {
            D3D_FEATURE_LEVEL_11_0,
            D3D_FEATURE_LEVEL_10_1,
            D3D_FEATURE_LEVEL_10_0,
        };
        HRESULT dhr = D3D11CreateDevice(
            best_adapter.Get(),
            D3D_DRIVER_TYPE_UNKNOWN,
            nullptr,
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            levels,
            static_cast<UINT>(sizeof(levels) / sizeof(levels[0])),
            D3D11_SDK_VERSION,
            &d3d_dev,
            nullptr,
            &d3d_ctx);
        if (FAILED(dhr) || !d3d_dev || !d3d_ctx) {
            reset_dxgi();
            return false;
        }

        HRESULT dupl_hr = output1->DuplicateOutput(d3d_dev.Get(), &dupl);
        if (FAILED(dupl_hr) || !dupl) {
            reset_dxgi();
            return false;
        }

        DXGI_OUTDUPL_DESC od{};
        dupl->GetDesc(&od);
        if (od.Rotation != DXGI_MODE_ROTATION_IDENTITY &&
            od.Rotation != DXGI_MODE_ROTATION_UNSPECIFIED) {
            dxgi_eligible = false;
            reset_dxgi();
            return false;
        }

        dupl_rect = best_desc.DesktopCoordinates;
        use_dxgi = true;
        return true;
    }

    bool ensure_staging(const D3D11_TEXTURE2D_DESC& td) {
        if (staging && staging_w == td.Width && staging_h == td.Height) {
            return true;
        }
        staging.Reset();
        staging_w = 0;
        staging_h = 0;
        D3D11_TEXTURE2D_DESC sd{};
        sd.Width = td.Width;
        sd.Height = td.Height;
        sd.MipLevels = 1;
        sd.ArraySize = 1;
        sd.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        sd.SampleDesc.Count = 1;
        sd.SampleDesc.Quality = 0;
        sd.Usage = D3D11_USAGE_STAGING;
        sd.BindFlags = 0;
        sd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        sd.MiscFlags = 0;
        if (FAILED(d3d_dev->CreateTexture2D(&sd, nullptr, &staging)) || !staging) {
            return false;
        }
        staging_w = td.Width;
        staging_h = td.Height;
        return true;
    }

    bool grab_gdi_into_src(DWORD* last_err = nullptr) {
        SetLastError(0);
        HDC sdc = GetDC(nullptr);
        if (!sdc) {
            if (last_err) *last_err = GetLastError();
            return false;
        }
        BOOL ok = BitBlt(src_dib.dc, 0, 0, sw, sh, sdc, sx, sy, SRCCOPY);
        const DWORD err = ok ? 0u : GetLastError();
        ReleaseDC(nullptr, sdc);
        if (ok) {
            GdiFlush();
            have_any_frame = true;
        }
        if (last_err) *last_err = err;
        return ok != FALSE;
    }

    bool acquire_dxgi_once(UINT timeout_ms, HRESULT& out_hr) {
        DXGI_OUTDUPL_FRAME_INFO frame_info{};
        ComPtr<IDXGIResource> desktop_res;
        out_hr = dupl->AcquireNextFrame(timeout_ms, &frame_info, &desktop_res);
        if (out_hr == DXGI_ERROR_WAIT_TIMEOUT) {
            if (!have_dxgi_frame) {
                if (grab_gdi_into_src()) {
                    have_dxgi_frame = true;
                }
            }
            return true;
        }
        if (FAILED(out_hr)) {
            return false;
        }

        // Mouse-only update (cursor move / shape change without desktop pixel present):
        // keep DXGI active, release frame immediately, and reuse clean src_dib with zero GPU copy.
        if (frame_info.LastPresentTime.QuadPart == 0) {
            desktop_res.Reset();
            dupl->ReleaseFrame();
            if (!have_dxgi_frame) {
                if (grab_gdi_into_src()) {
                    have_dxgi_frame = true;
                }
            }
            return true;
        }

        ComPtr<ID3D11Texture2D> tex;
        bool gpu_copied = false;
        UINT tex_w = 0;
        UINT tex_h = 0;
        if (desktop_res && SUCCEEDED(desktop_res.As(&tex)) && tex) {
            D3D11_TEXTURE2D_DESC td{};
            tex->GetDesc(&td);
            if (td.Format == DXGI_FORMAT_B8G8R8A8_UNORM && ensure_staging(td)) {
                d3d_ctx->CopyResource(staging.Get(), tex.Get());
                gpu_copied = true;
                tex_w = td.Width;
                tex_h = td.Height;
            }
        }
        tex.Reset();
        desktop_res.Reset();
        // Release DWM frame immediately before CPU Map and scaling so compositor never stalls.
        dupl->ReleaseFrame();

        if (!gpu_copied) {
            out_hr = E_FAIL;
            return false;
        }

        D3D11_MAPPED_SUBRESOURCE mapped{};
        HRESULT map_hr = d3d_ctx->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped);
        if (FAILED(map_hr) || !mapped.pData) {
            out_hr = FAILED(map_hr) ? map_hr : E_FAIL;
            return false;
        }

        const int out_l = dupl_rect.left;
        const int out_t = dupl_rect.top;
        const int copy_l = std::max(sx, out_l);
        const int copy_t = std::max(sy, out_t);
        const int copy_r = std::min(sx + sw, out_l + int(tex_w));
        const int copy_b = std::min(sy + sh, out_t + int(tex_h));

        if (copy_l != sx || copy_t != sy || copy_r != (sx + sw) || copy_b != (sy + sh)) {
            std::memset(src_dib.pixels, 0, size_t(sw) * size_t(sh) * 4u);
        }
        if (copy_r > copy_l && copy_b > copy_t) {
            const int src_x_off = copy_l - out_l;
            const int src_y_off = copy_t - out_t;
            const int dst_x_off = copy_l - sx;
            const int dst_y_off = copy_t - sy;
            const size_t row_bytes = size_t(copy_r - copy_l) * 4u;
            const size_t dst_stride = size_t(sw) * 4u;
            const auto* src_base = static_cast<const BYTE*>(mapped.pData);
            auto* dst_base = static_cast<BYTE*>(src_dib.pixels);
            for (int y = 0; y < (copy_b - copy_t); ++y) {
                const BYTE* srow = src_base + size_t(src_y_off + y) * mapped.RowPitch + size_t(src_x_off) * 4u;
                BYTE* drow = dst_base + size_t(dst_y_off + y) * dst_stride + size_t(dst_x_off) * 4u;
                std::memcpy(drow, srow, row_bytes);
            }
        }
        d3d_ctx->Unmap(staging.Get(), 0);
        have_dxgi_frame = true;
        have_any_frame = true;
        return true;
    }

    void draw_cursor(HDC target_dc) const {
        CURSORINFO ci{};
        ci.cbSize = sizeof(ci);
        if (!GetCursorInfo(&ci)) return;
        if ((ci.flags & CURSOR_SHOWING) == 0 || !ci.hCursor) return;

        int hot_x = 0;
        int hot_y = 0;
        ICONINFO ii{};
        if (GetIconInfo(ci.hCursor, &ii)) {
            hot_x = int(ii.xHotspot);
            hot_y = int(ii.yHotspot);
            if (ii.hbmMask) DeleteObject(ii.hbmMask);
            if (ii.hbmColor) DeleteObject(ii.hbmColor);
        }

        const int cx = ci.ptScreenPos.x - sx - hot_x;
        const int cy = ci.ptScreenPos.y - sy - hot_y;
        DrawIconEx(target_dc, cx, cy, ci.hCursor, 0, 0, 0, nullptr, DI_NORMAL);
    }

    void open(int req_x, int req_y, int req_w, int req_h, int max_height) {
        enable_per_monitor_dpi_v2();
        const int prim_w = GetSystemMetrics(SM_CXSCREEN);
        const int prim_h = GetSystemMetrics(SM_CYSCREEN);
        if (prim_w <= 0 || prim_h <= 0) throw Failure{"primary screen metrics", E_FAIL};

        if (req_w <= 0 || req_h <= 0 || req_w > 65536 || req_h > 65536 ||
            req_x < -65536 || req_x > 65536 || req_y < -65536 || req_y > 65536) {
            sx = 0;
            sy = 0;
            sw = prim_w;
            sh = prim_h;
        } else {
            int vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
            int vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
            int vw = GetSystemMetrics(SM_CXVIRTUALSCREEN);
            int vh = GetSystemMetrics(SM_CYVIRTUALSCREEN);
            if (vw <= 0 || vh <= 0) {
                vx = 0;
                vy = 0;
                vw = prim_w;
                vh = prim_h;
            }
            RECT virt{vx, vy, vx + vw, vy + vh};
            RECT cand{req_x, req_y, req_x + req_w, req_y + req_h};
            RECT inter{};
            if (IntersectRect(&inter, &virt, &cand) &&
                (inter.right - inter.left) >= 2 &&
                (inter.bottom - inter.top) >= 2) {
                sx = req_x;
                sy = req_y;
                sw = req_w;
                sh = req_h;
            } else {
                sx = 0;
                sy = 0;
                sw = prim_w;
                sh = prim_h;
            }
        }

        double scale = 1.0;
        if (max_height <= 0) {
            scale = std::min({1.0, 4096.0 / double(sw), 4096.0 / double(sh)});
        } else {
            scale = std::min({1.0, double(max_height) / double(sh), 4096.0 / double(sw), 4096.0 / double(sh)});
        }
        width = std::clamp(std::max(2, int(std::lround(double(sw) * scale)) / 2 * 2), 2, 4096);
        height = std::clamp(std::max(2, int(std::lround(double(sh) * scale)) / 2 * 2), 2, 4096);
        direct_1to1 = (width == sw && height == sh);

        if (!src_dib.create(sw, sh, false)) {
            throw Failure{"source screen buffer", E_FAIL};
        }
        if (!direct_1to1 && !comp_dib.create(sw, sh, false)) {
            throw Failure{"compose screen buffer", E_FAIL};
        }
        if (!dst_dib.create(width, height, !direct_1to1)) {
            throw Failure{"screen buffer", E_FAIL};
        }
        pixels = dst_dib.pixels;

        dxgi_eligible = false;
        have_dxgi_frame = false;
        have_any_frame = false;
        dxgi_recreate_count = 0;
        next_dxgi_retry = 0;
        if (!init_dxgi() && dxgi_eligible) {
            next_dxgi_retry = now() + second / 2;
        }
    }

    void grab(bool first_frame) {
        // Throttled DXGI self-recovery after UAC / Alt+Tab / fullscreen mode switch (every 500 ms, up to 64 attempts).
        if (!use_dxgi && dxgi_eligible && dxgi_recreate_count < 64 && now() >= next_dxgi_retry) {
            ++dxgi_recreate_count;
            if (!init_dxgi()) {
                next_dxgi_retry = now() + second / 2;
            }
        }

        bool frame_ok = false;
        if (use_dxgi) {
            HRESULT hr = S_OK;
            const UINT timeout_ms = (first_frame || !have_dxgi_frame) ? 250u : 0u;
            if (acquire_dxgi_once(timeout_ms, hr)) {
                frame_ok = true;
            } else {
                const bool can_instant_reinit =
                    (hr == DXGI_ERROR_ACCESS_LOST || hr == DXGI_ERROR_INVALID_CALL) &&
                    dxgi_recreate_count < 64 &&
                    now() >= next_dxgi_retry;
                reset_dxgi();
                next_dxgi_retry = now() + second / 2;
                if (can_instant_reinit) {
                    ++dxgi_recreate_count;
                    if (init_dxgi()) {
                        HRESULT hr2 = S_OK;
                        if (acquire_dxgi_once(250u, hr2)) {
                            frame_ok = true;
                        } else {
                            reset_dxgi();
                            next_dxgi_retry = now() + second / 2;
                        }
                    }
                }
            }
        }

        if (!frame_ok) {
            DWORD gdi_err = 0;
            if (!grab_gdi_into_src(&gdi_err)) {
                if (have_any_frame) {
                    // Temporary Secure Desktop (UAC / Ctrl+Alt+Del): hold last clean frame in src_dib.
                } else if (gdi_err == ERROR_ACCESS_DENIED) {
                    // Initial frame coincides with Secure Desktop: keep zeroed src_dib until desktop returns.
                } else {
                    throw Failure{"screen capture", gdi_err ? HRESULT_FROM_WIN32(gdi_err) : E_FAIL};
                }
            }
        }

        const size_t src_bytes = size_t(sw) * size_t(sh) * 4u;
        if (direct_1to1) {
            std::memcpy(dst_dib.pixels, src_dib.pixels, src_bytes);
            draw_cursor(dst_dib.dc);
        } else {
            std::memcpy(comp_dib.pixels, src_dib.pixels, src_bytes);
            draw_cursor(comp_dib.dc);
            if (!StretchBlt(dst_dib.dc, 0, 0, width, height, comp_dib.dc, 0, 0, sw, sh, SRCCOPY)) {
                throw Failure{"screen scale", E_FAIL};
            }
        }
        GdiFlush();
    }

    ~Screen() { reset_dxgi(); }
};

static UINT32 compute_video_bitrate(int width, int height, int fps) {
    const long long area = static_cast<long long>(width) * static_cast<long long>(height);
    if (height <= 720 && area <= 1'350'000LL) {
        if (fps <= 15) return 2'500'000u;
        if (fps <= 30) return 4'500'000u;
        return 10'000'000u;
    }
    if (height <= 1200 && area <= 2'850'000LL) {
        return (fps <= 30) ? 10'000'000u : 14'000'000u;
    }
    if (area <= 3'800'000LL) {
        return (fps <= 30) ? 14'000'000u : 24'000'000u;
    }
    return (fps <= 30) ? 16'000'000u : 24'000'000u;
}

static ComPtr<IMFMediaType> make_type(GUID major, GUID format) {
    ComPtr<IMFMediaType> t;
    OK(MFCreateMediaType(&t));
    OK(t->SetGUID(MF_MT_MAJOR_TYPE, major));
    OK(t->SetGUID(MF_MT_SUBTYPE, format));
    return t;
}

static void write_sample(IMFSinkWriter* writer, DWORD stream, const void* data, DWORD size, Tick start, Tick duration) {
    ComPtr<IMFMediaBuffer> buffer;
    OK(MFCreateMemoryBuffer(size, &buffer));
    BYTE* dest = nullptr;
    OK(buffer->Lock(&dest, nullptr, nullptr));
    std::memcpy(dest, data, size);
    OK(buffer->Unlock());
    OK(buffer->SetCurrentLength(size));
    ComPtr<IMFSample> s;
    OK(MFCreateSample(&s));
    OK(s->AddBuffer(buffer.Get()));
    OK(s->SetSampleTime(start));
    OK(s->SetSampleDuration(duration));
    OK(writer->WriteSample(stream, s.Get()));
}

static DWORD configure_video(IMFSinkWriter* writer, const Screen& screen, int fps, UINT32 bitrate, bool set_level52) {
    DWORD index = 0;
    for (bool encoded : {true, false}) {
        auto t = make_type(MFMediaType_Video, encoded ? MFVideoFormat_H264 : MFVideoFormat_RGB32);
        OK(MFSetAttributeSize(t.Get(), MF_MT_FRAME_SIZE, screen.width, screen.height));
        OK(MFSetAttributeRatio(t.Get(), MF_MT_FRAME_RATE, fps, 1));
        OK(MFSetAttributeRatio(t.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1));
        OK(t->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive));
        if (encoded) {
            OK(t->SetUINT32(MF_MT_AVG_BITRATE, bitrate));
            if (set_level52) {
                OK(t->SetUINT32(MF_MT_MPEG2_LEVEL, eAVEncH264VLevel5_2));
            }
            OK(writer->AddStream(t.Get(), &index));
        } else {
            OK(t->SetUINT32(MF_MT_DEFAULT_STRIDE, screen.width * 4));
            OK(writer->SetInputMediaType(index, t.Get(), nullptr));
        }
    }
    return index;
}

static DWORD configure_audio(IMFSinkWriter* writer, int audio_bps) {
    DWORD index = 0;
    for (bool encoded : {true, false}) {
        auto t = make_type(MFMediaType_Audio, encoded ? MFAudioFormat_AAC : MFAudioFormat_PCM);
        OK(t->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, 2));
        OK(t->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, rate));
        OK(t->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16));
        OK(t->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, encoded ? UINT32(audio_bps / 8) : UINT32(rate * 4)));
        if (encoded) {
            OK(writer->AddStream(t.Get(), &index));
        } else {
            OK(t->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT, 4));
            OK(writer->SetInputMediaType(index, t.Get(), nullptr));
        }
    }
    return index;
}

struct CliArgs {
    const wchar_t* out_path = nullptr;
    bool video = false;
    bool mic = false;
    bool loop = false;
    int src_x = 0;
    int src_y = 0;
    int src_w = 0;
    int src_h = 0;
    int max_height = 0;
    int fps = 30;
    int audio_bps = 192000;
};

static bool parse_int_strict(const wchar_t* s, int& out) {
    if (!s || s[0] == L'\0') return false;
    wchar_t* end = nullptr;
    errno = 0;
    long val = std::wcstol(s, &end, 10);
    if (errno != 0 || !end || *end != L'\0') return false;
    if (val < -100000000L || val > 100000000L) return false;
    out = static_cast<int>(val);
    return true;
}

static bool parse_cli(int argc, wchar_t** argv, CliArgs& cfg) {
    if (argc != 12 || !argv[1] || argv[1][0] == L'\0') return false;
    cfg.out_path = argv[1];
    int v = 0, m = 0, l = 0;
    if (!parse_int_strict(argv[2], v) || (v != 0 && v != 1)) return false;
    if (!parse_int_strict(argv[3], m) || (m != 0 && m != 1)) return false;
    if (!parse_int_strict(argv[4], l) || (l != 0 && l != 1)) return false;
    cfg.video = (v != 0);
    cfg.mic = (m != 0);
    cfg.loop = (l != 0);
    if (!cfg.video && !cfg.mic && !cfg.loop) return false;
    if (!parse_int_strict(argv[5], cfg.src_x) ||
        !parse_int_strict(argv[6], cfg.src_y) ||
        !parse_int_strict(argv[7], cfg.src_w) ||
        !parse_int_strict(argv[8], cfg.src_h)) {
        return false;
    }
    if (!parse_int_strict(argv[9], cfg.max_height)) return false;
    if (cfg.max_height != 0 && cfg.max_height != 720 && cfg.max_height != 1080 && cfg.max_height != 1440) {
        return false;
    }
    if (!parse_int_strict(argv[10], cfg.fps)) return false;
    if (cfg.fps != 15 && cfg.fps != 30 && cfg.fps != 60) return false;
    if (!parse_int_strict(argv[11], cfg.audio_bps)) return false;
    if (cfg.audio_bps != 96000 && cfg.audio_bps != 128000 && cfg.audio_bps != 192000 &&
        cfg.audio_bps != 256000 && cfg.audio_bps != 320000) {
        return false;
    }
    return true;
}

static void capture(HANDLE control, const CliArgs& cfg) {
    Screen screen;
    Source microphone, playback;
    if (cfg.video) screen.open(cfg.src_x, cfg.src_y, cfg.src_w, cfg.src_h, cfg.max_height);
    if (cfg.mic) microphone.open(false);
    if (cfg.loop) playback.open(true);

    ComPtr<IMFByteStream> file;
    OK(MFCreateFile(MF_ACCESSMODE_WRITE, MF_OPENMODE_FAIL_IF_EXIST, MF_FILEFLAGS_NONE, cfg.out_path, &file));

    const bool need_level52 = cfg.video && (
        screen.width > 1920 ||
        screen.height > 1088 ||
        (static_cast<long long>(screen.width) * screen.height * cfg.fps) > (1920LL * 1088 * 30));
    const UINT32 video_bps = cfg.video ? compute_video_bitrate(screen.width, screen.height, cfg.fps) : 0u;

    struct WriterAttempt {
        BOOL hw;
        bool level52;
    };
    std::vector<WriterAttempt> attempts;
    if (need_level52) {
        attempts = {{TRUE, true}, {TRUE, false}, {FALSE, true}, {FALSE, false}};
    } else {
        attempts = {{TRUE, false}, {FALSE, false}};
    }

    ComPtr<IMFSinkWriter> writer;
    DWORD vs = 0, as = 0;
    bool started = false;
    Failure last_error{"sink writer init", E_FAIL};

    for (const auto& att : attempts) {
        writer.Reset();
        OK(file->SetCurrentPosition(0));
        OK(file->SetLength(0));
        try {
            ComPtr<IMFAttributes> attrs;
            OK(MFCreateAttributes(&attrs, 2));
            OK(attrs->SetGUID(MF_TRANSCODE_CONTAINERTYPE, MFTranscodeContainerType_FMPEG4));
            OK(attrs->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, att.hw));
            OK(MFCreateSinkWriterFromURL(nullptr, file.Get(), attrs.Get(), &writer));
            vs = cfg.video ? configure_video(writer.Get(), screen, cfg.fps, video_bps, att.level52) : 0;
            as = (cfg.mic || cfg.loop) ? configure_audio(writer.Get(), cfg.audio_bps) : 0;
            OK(writer->BeginWriting());
            started = true;
            break;
        } catch (const Failure& err) {
            last_error = err;
        }
    }
    if (!started) {
        writer.Reset();
        file.Reset();
        DeleteFileW(cfg.out_path);
        throw last_error;
    }

    HighResTimer timer_period;
    Tick origin = now(), frame = 0, consumed = 0, next_space = 0;
    microphone.origin = playback.origin = origin;
    std::vector<short> mixed(960 * 2);
    bool ready = false;
    const DWORD sleep_ms = (cfg.fps >= 60) ? 1 : 3;
    const auto folder_path = std::filesystem::path(cfg.out_path).parent_path();
    const wchar_t* space_dir = folder_path.empty() ? L"." : folder_path.c_str();

    try {
        for (;;) {
            Tick elapsed = now() - origin;
            DWORD available = 0;
            bool stop = !PeekNamedPipe(control, nullptr, 0, nullptr, &available, nullptr) || available;
            if (elapsed >= next_space) {
                ULARGE_INTEGER free_bytes{};
                if (!GetDiskFreeSpaceExW(space_dir, &free_bytes, nullptr, nullptr) ||
                    free_bytes.QuadPart < 128ull * 1024 * 1024) {
                    throw Failure{"free disk space", HRESULT_FROM_WIN32(ERROR_DISK_FULL)};
                }
                next_space = elapsed + second;
            }
            microphone.drain(consumed);
            playback.drain(consumed);
            if (cfg.video && elapsed >= frame * second / cfg.fps && !stop) {
                const bool first_frame = (frame == 0);
                frame = elapsed * cfg.fps / second;
                screen.grab(first_frame);
                write_sample(
                    writer.Get(),
                    vs,
                    screen.pixels,
                    DWORD(screen.width) * DWORD(screen.height) * 4u,
                    frame * second / cfg.fps,
                    second / cfg.fps);
                ++frame;
            }
            Tick until = (elapsed - (stop ? 0 : second / 10)) * rate / second;
            while ((cfg.mic || cfg.loop) && consumed + 960 <= until) {
                for (int i = 0; i < 960; ++i) {
                    for (int ch = 0; ch < 2; ++ch) {
                        int value = microphone.take(consumed + i, ch) + playback.take(consumed + i, ch);
                        mixed[2 * i + ch] = short(std::clamp(value, -32768, 32767));
                    }
                }
                write_sample(writer.Get(), as, mixed.data(), 3840, consumed * second / rate, second / 50);
                consumed += 960;
            }
            if (!ready && (consumed || (!(cfg.mic || cfg.loop) && frame))) {
                puts("READY");
                fflush(stdout);
                ready = true;
            }
            if (stop) break;
            Sleep(sleep_ms);
        }
    } catch (...) {
        writer->Finalize();
        throw;
    }
    OK(writer->Finalize());
}

int wmain(int argc, wchar_t** argv) {
    CliArgs cfg;
    if (!parse_cli(argc, argv, cfg)) return 2;
    HANDLE control = GetStdHandle(STD_INPUT_HANDLE);
    if (!control || control == INVALID_HANDLE_VALUE || GetFileType(control) != FILE_TYPE_PIPE) {
        fprintf(stderr, "desktop control pipe (0x%08lx)\n", static_cast<unsigned long>(E_INVALIDARG));
        return 1;
    }
    bool com_init = false;
    bool mf_init = false;
    try {
        OK(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
        com_init = true;
        OK(MFStartup(MF_VERSION));
        mf_init = true;
        capture(control, cfg);
        MFShutdown();
        CoUninitialize();
        return 0;
    } catch (const Failure& error) {
        if (mf_init) MFShutdown();
        if (com_init) CoUninitialize();
        fprintf(stderr, "%s (0x%08lx)\n", error.stage, static_cast<unsigned long>(error.code));
        return 1;
    }
}
