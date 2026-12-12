// Produce synthetic AAC and H.264 locally. No microphone, display, speaker or existing input.
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <cstdio>

using Microsoft::WRL::ComPtr;
#define OK(call) do { if (FAILED(call)) return __LINE__; } while (0)

static int format(IMFMediaType* type, bool video, bool encoded) {
    OK(type->SetGUID(MF_MT_MAJOR_TYPE, video?MFMediaType_Video:MFMediaType_Audio));
    if (video) {
        OK(type->SetGUID(MF_MT_SUBTYPE, encoded?MFVideoFormat_H264:MFVideoFormat_NV12));
        OK(type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive));
        OK(MFSetAttributeSize(type,MF_MT_FRAME_SIZE,320,192));
        OK(MFSetAttributeRatio(type,MF_MT_FRAME_RATE,10,1));
        OK(MFSetAttributeRatio(type,MF_MT_PIXEL_ASPECT_RATIO,1,1));
        if (encoded) OK(type->SetUINT32(MF_MT_AVG_BITRATE,500000));
    } else {
        OK(type->SetGUID(MF_MT_SUBTYPE,encoded?MFAudioFormat_AAC:MFAudioFormat_PCM));
        OK(type->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND,48000));
        OK(type->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS,2));
        OK(type->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE,16));
        OK(type->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND,encoded?16000:192000));
        if (!encoded) OK(type->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT,4));
    }
    return 0;
}

static int write_file(const wchar_t* path, int mask) {
    if (GetFileAttributesW(path)!=INVALID_FILE_ATTRIBUTES) return 2;
    ComPtr<IMFSinkWriter> writer;
    OK(MFCreateSinkWriterFromURL(path,nullptr,nullptr,&writer));
    DWORD streams[2];
    for (unsigned i=0;i<2;++i) {
        if (!(mask & (1<<i))) continue;
        ComPtr<IMFMediaType> out, in;
        OK(MFCreateMediaType(&out));
        OK(MFCreateMediaType(&in));
        if (format(out.Get(),i==1,true) || format(in.Get(),i==1,false)) return 3;
        OK(writer->AddStream(out.Get(),&streams[i]));
        OK(writer->SetInputMediaType(streams[i],in.Get(),nullptr));
    }
    OK(writer->BeginWriting());
    for (unsigned step=0;step<(mask==3?62u:20u);++step) {
        for (unsigned i=0;i<2;++i) {
            if (!(mask & (1<<i))) continue;
            const DWORD size = i?320*192*3/2:4800*4;
            ComPtr<IMFMediaBuffer> block;
            OK(MFCreateMemoryBuffer(size,&block));
            BYTE* ptr;
            OK(block->Lock(&ptr,nullptr,nullptr));
            if (i) {
                memset(ptr,32+step*3,320*192);
                memset(ptr+320*192,128,320*192/2);
            } else {
                for (DWORD k=0;k<size/2;++k) reinterpret_cast<short*>(ptr)[k]=(k%200<100?150:-150);
            }
            OK(block->Unlock());
            OK(block->SetCurrentLength(size));
            ComPtr<IMFSample> sample;
            OK(MFCreateSample(&sample));
            OK(sample->AddBuffer(block.Get()));
            OK(sample->SetSampleTime(step*1000000LL));
            OK(sample->SetSampleDuration(1000000LL));
            OK(writer->WriteSample(streams[i],sample.Get()));
        }
    }
    OK(writer->Finalize());
    return 0;
}

int wmain(int argc, wchar_t** argv) {
    if (argc!=3 || _wcsnicmp(argv[1],L"D:\\SkynetVS-Lab\\",16)) return 1;
    const int mask = _wtoi(argv[2]);
    if (mask<1 || mask>3) return 1;
    OK(CoInitializeEx(nullptr,COINIT_MULTITHREADED));
    OK(MFStartup(MF_VERSION));
    int status=write_file(argv[1],mask);
    MFShutdown();
    CoUninitialize();
    return status;
}
