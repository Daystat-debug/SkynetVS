// The Desktop UI owns stdin. Closing it (including a parent crash) finalizes the file.
#define NOMINMAX
#include <windows.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <algorithm>
#include <vector>
#include <cstdio>
#include <cmath>
#include <filesystem>

using Microsoft::WRL::ComPtr;
using Tick = long long;
constexpr int rate = 48000;
constexpr Tick second = 10000000;
struct Failure { const char* stage; HRESULT code; };
void check(HRESULT code, const char* stage) { if (FAILED(code)) throw Failure{stage, code}; }
#define OK(expr) check((expr), #expr)

Tick now() {
    LARGE_INTEGER tick, frequency;
    QueryPerformanceCounter(&tick);
    QueryPerformanceFrequency(&frequency);
    return Tick(double(tick.QuadPart) * second / frequency.QuadPart);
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
        check(devices->GetDefaultAudioEndpoint(loop ? eRender : eCapture, eConsole, &device),loop?"playback device":"microphone");
        OK(device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, &client));
        WAVEFORMATEX fmt{WAVE_FORMAT_PCM,2,rate,rate*4,4,16,0};
        DWORD flags = AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY;
        if (loop) flags |= AUDCLNT_STREAMFLAGS_LOOPBACK;
        OK(client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, second/2, 0, &fmt, nullptr));
        OK(client->GetService(IID_PPV_ARGS(&reader)));
        OK(client->Start());
    }
    void drain(Tick consumed) {
        if (!reader) return;
        UINT32 n;
        for (;;) {
            OK(reader->GetNextPacketSize(&n));
            if (!n) break;
            BYTE* bytes; DWORD flags; UINT64 stamp;
            OK(reader->GetBuffer(&bytes,&n,&flags,nullptr,&stamp));
            Tick start = ((flags & AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR ? now()-Tick(n)*second/rate : Tick(stamp))-origin)*rate/second;
            auto data = reinterpret_cast<const short*>(bytes);
            for (UINT32 i=0;i<n;++i) {
                Tick pos=start+i;
                if (pos<consumed || pos>=consumed+rate) continue;
                for(int ch=0;ch<2;++ch) ring[(pos%rate)*2+ch]=(flags&AUDCLNT_BUFFERFLAGS_SILENT)?0:data[2*i+ch];
            }
            OK(reader->ReleaseBuffer(n));
        }
    }
    int take(Tick frame,int ch) {
        auto& sample=ring[(frame%rate)*2+ch];
        int value=sample; sample=0; return value;
    }
};

struct Screen {
    HDC screen=nullptr, context=nullptr;
    HBITMAP image=nullptr;
    HGDIOBJ previous=nullptr;
    int width=0,height=0,sw=0,sh=0;
    void* pixels=nullptr;
    void open(int limit) {
        SetProcessDPIAware();
        sw=GetSystemMetrics(SM_CXSCREEN); sh=GetSystemMetrics(SM_CYSCREEN);
        double scale=std::min({1.,double(limit)/sh,double(limit)*16/9/sw});
        width=int(sw*scale)/2*2; height=int(sh*scale)/2*2;
        screen=GetDC(nullptr); context=CreateCompatibleDC(screen);
        BITMAPINFO info{}; auto& h=info.bmiHeader;
        h.biSize=sizeof(h); h.biWidth=width; h.biHeight=-height;
        h.biPlanes=1; h.biBitCount=32; h.biCompression=BI_RGB;
        image=CreateDIBSection(screen,&info,DIB_RGB_COLORS,&pixels,nullptr,0);
        if (!context || !image) throw Failure{"screen buffer",E_FAIL};
        previous=SelectObject(context,image);
        SetStretchBltMode(context,COLORONCOLOR);
    }
    void grab() {
        if (!StretchBlt(context,0,0,width,height,screen,0,0,sw,sh,SRCCOPY|CAPTUREBLT)) throw Failure{"screen capture",E_FAIL};
        GdiFlush();
    }
    ~Screen() {
        if(previous) SelectObject(context,previous);
        if(image) DeleteObject(image);
        if(context) DeleteDC(context);
        if(screen) ReleaseDC(nullptr,screen);
    }
};

ComPtr<IMFMediaType> type(GUID major,GUID format) {
    ComPtr<IMFMediaType> t; OK(MFCreateMediaType(&t));
    OK(t->SetGUID(MF_MT_MAJOR_TYPE,major)); OK(t->SetGUID(MF_MT_SUBTYPE,format)); return t;
}
void sample(IMFSinkWriter* writer,DWORD stream,void* data,DWORD size,Tick start,Tick duration) {
    ComPtr<IMFMediaBuffer> buffer; OK(MFCreateMemoryBuffer(size,&buffer));
    BYTE* dest; OK(buffer->Lock(&dest,nullptr,nullptr)); memcpy(dest,data,size);
    OK(buffer->Unlock()); OK(buffer->SetCurrentLength(size));
    ComPtr<IMFSample> s; OK(MFCreateSample(&s)); OK(s->AddBuffer(buffer.Get()));
    OK(s->SetSampleTime(start)); OK(s->SetSampleDuration(duration)); OK(writer->WriteSample(stream,s.Get()));
}
DWORD configure(IMFSinkWriter* writer, bool video, Screen& screen,int fps,int bitrate) {
    DWORD index=0;
    for(bool encoded : {true,false}) {
        auto t=video?type(MFMediaType_Video,encoded?MFVideoFormat_H264:MFVideoFormat_RGB32):
                     type(MFMediaType_Audio,encoded?MFAudioFormat_AAC:MFAudioFormat_PCM);
        if(video) {
            OK(MFSetAttributeSize(t.Get(),MF_MT_FRAME_SIZE,screen.width,screen.height));
            OK(MFSetAttributeRatio(t.Get(),MF_MT_FRAME_RATE,fps,1));
            OK(MFSetAttributeRatio(t.Get(),MF_MT_PIXEL_ASPECT_RATIO,1,1));
            OK(t->SetUINT32(MF_MT_INTERLACE_MODE,MFVideoInterlace_Progressive));
            if(encoded) OK(t->SetUINT32(MF_MT_AVG_BITRATE,bitrate));
            else OK(t->SetUINT32(MF_MT_DEFAULT_STRIDE,screen.width*4));
        } else {
            OK(t->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS,2)); OK(t->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND,rate));
            OK(t->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE,16));
            OK(t->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND,encoded?bitrate/8:rate*4));
            if(!encoded) OK(t->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT,4));
        }
        if(encoded) OK(writer->AddStream(t.Get(),&index));
        else OK(writer->SetInputMediaType(index,t.Get(),nullptr));
    }
    return index;
}

void capture(wchar_t** argv) {
    HANDLE control=GetStdHandle(STD_INPUT_HANDLE);
    if(GetFileType(control)!=FILE_TYPE_PIPE) throw Failure{"desktop control pipe",E_INVALIDARG};
    const bool video=_wtoi(argv[2])!=0,mic=_wtoi(argv[3])!=0,loop=_wtoi(argv[4])!=0;
    int quality=_wtoi(argv[5]),audioRate=_wtoi(argv[6]);
    int fps=quality?30:15;
    Screen screen;
    Source microphone,playback;
    if(video) screen.open(quality?1080:720);
    if(mic) microphone.open(false);
    if(loop) playback.open(true);
    ComPtr<IMFAttributes> attrs; OK(MFCreateAttributes(&attrs,2));
    OK(attrs->SetGUID(MF_TRANSCODE_CONTAINERTYPE,MFTranscodeContainerType_FMPEG4));
    OK(attrs->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS,TRUE));
    ComPtr<IMFByteStream> file;
    OK(MFCreateFile(MF_ACCESSMODE_WRITE,MF_OPENMODE_FAIL_IF_EXIST,MF_FILEFLAGS_NONE,argv[1],&file));
    ComPtr<IMFSinkWriter> writer; OK(MFCreateSinkWriterFromURL(nullptr,file.Get(),attrs.Get(),&writer));
    DWORD vs=video?configure(writer.Get(),true,screen,fps,quality?8000000:2500000):0;
    DWORD as=(mic||loop)?configure(writer.Get(),false,screen,fps,audioRate):0;
    OK(writer->BeginWriting());
    Tick origin=now(),frame=0,consumed=0,nextSpace=0;
    microphone.origin=playback.origin=origin;
    std::vector<short> mixed(960*2);
    bool ready=false;
    try {
        for(;;) {
            Tick elapsed=now()-origin;
            DWORD available=0;
            bool stop=!PeekNamedPipe(control,nullptr,0,nullptr,&available,nullptr)||available;
            if(elapsed>=nextSpace) {
                ULARGE_INTEGER free{};
                auto folder=std::filesystem::path(argv[1]).parent_path();
                if(!GetDiskFreeSpaceExW(folder.c_str(),&free,nullptr,nullptr)||free.QuadPart<128ull*1024*1024)
                    throw Failure{"free disk space",HRESULT_FROM_WIN32(ERROR_DISK_FULL)};
                nextSpace=elapsed+second;
            }
            microphone.drain(consumed); playback.drain(consumed);
            if(video && elapsed>=frame*second/fps && !stop) {
                frame=elapsed*fps/second;
                screen.grab(); sample(writer.Get(),vs,screen.pixels,screen.width*screen.height*4,frame*second/fps,second/fps);
                ++frame;
            }
            Tick until=(elapsed-(stop?0:second/10))*rate/second;
            while((mic||loop) && consumed+960<=until) {
                for(int i=0;i<960;++i) for(int ch=0;ch<2;++ch) {
                    int value=microphone.take(consumed+i,ch)+playback.take(consumed+i,ch);
                    mixed[2*i+ch]=short(std::clamp(value,-32768,32767));
                }
                sample(writer.Get(),as,mixed.data(),3840,consumed*second/rate,second/50);
                consumed+=960;
            }
            if(!ready && (consumed || (!(mic||loop) && frame))) { puts("READY"); fflush(stdout); ready=true; }
            if(stop) break;
            Sleep(4);
        }
    } catch(...) { writer->Finalize(); throw; }
    OK(writer->Finalize());
}
int wmain(int argc,wchar_t** argv) {
    if(argc!=7) return 2;
    try {
        OK(CoInitializeEx(nullptr,COINIT_MULTITHREADED)); OK(MFStartup(MF_VERSION));
        capture(argv); MFShutdown(); CoUninitialize(); return 0;
    } catch(const Failure& error) { fprintf(stderr,"%s (0x%08lx)\n",error.stage,error.code); return 1; }
}
