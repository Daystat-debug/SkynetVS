// Read-only Windows Media Foundation decode, never creates a renderer.
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <cstdio>

using Microsoft::WRL::ComPtr;
#define OK(call) if (FAILED(call)) return __LINE__

static int decode(const wchar_t* path) {
    ComPtr<IMFSourceReader> input;
    OK(MFCreateSourceReaderFromURL(path, nullptr, &input));
    const DWORD track = MF_SOURCE_READER_FIRST_AUDIO_STREAM;
    ComPtr<IMFMediaType> source, pcm, format, extra;
    OK(input->GetNativeMediaType(0, 0, &source));
    if (input->GetNativeMediaType(1, 0, &extra) != MF_E_INVALIDSTREAMNUMBER) return __LINE__;
    GUID kind, encoding;
    OK(source->GetGUID(MF_MT_MAJOR_TYPE, &kind));
    OK(source->GetGUID(MF_MT_SUBTYPE, &encoding));
    if (kind != MFMediaType_Audio) return __LINE__;
    OK(MFCreateMediaType(&pcm));
    OK(pcm->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio));
    OK(pcm->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_PCM));
    OK(input->SetCurrentMediaType(track, nullptr, pcm.Get()));
    OK(input->GetCurrentMediaType(track, &format));
    UINT32 hz, channels, align;
    OK(format->GetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, &hz));
    OK(format->GetUINT32(MF_MT_AUDIO_NUM_CHANNELS, &channels));
    OK(format->GetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT, &align));
    if (!hz || !align || !channels) return __LINE__;
    unsigned long long bytes = 0;
    for (;;) {
        ComPtr<IMFSample> sample;
        DWORD flags = 0, size = 0;
        OK(input->ReadSample(track, 0, nullptr, &flags, nullptr, &sample));
        if (flags & MF_SOURCE_READERF_ERROR) return __LINE__;
        if (sample) {
            OK(sample->GetTotalLength(&size));
            if (size % align) return __LINE__;
            bytes += size;
        }
        if (flags & MF_SOURCE_READERF_ENDOFSTREAM) break;
    }
    if (!bytes) return __LINE__;
    printf("{\"codec\":\"%s\",\"tracks\":1,\"hz\":%u,\"channels\":%u,\"pcm_frames\":%llu}\n",
           encoding==MFAudioFormat_AAC ? "AAC" : encoding==MFAudioFormat_PCM ? "PCM" : "other",
           hz,channels,bytes/align);
    return 0;
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 2) return 1;
    OK(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
    OK(MFStartup(MF_VERSION));
    int status = decode(argv[1]);
    MFShutdown();
    CoUninitialize();
    return status;
}
