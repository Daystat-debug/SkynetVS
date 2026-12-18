// Read-only review of the recorder's local containers. Never renders audio or video.
#include <windows.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>
#include <cstdio>

using Microsoft::WRL::ComPtr;
#define OK(call) do { if (FAILED(call)) return __LINE__; } while (0)
#define REQUIRE(cond) do { if (!(cond)) return __LINE__; } while (0)

struct Track {
    bool video = false;
    UINT32 width = 0, height = 0, rate = 0, channels = 0;
    unsigned samples = 0;
    LONGLONG first = -1, last = -1;
};

static int inspect(const wchar_t* path) {
    ComPtr<IMFByteStream> file;
    OK(MFCreateFile(MF_ACCESSMODE_READ, MF_OPENMODE_FAIL_IF_NOT_EXIST, MF_FILEFLAGS_NONE, path, &file));
    BYTE signature[12];
    ULONG n = 0;
    OK(file->Read(signature, sizeof(signature), &n));
    REQUIRE(n == sizeof(signature) && memcmp(signature+4,"ftyp",4)==0);
    OK(file->SetCurrentPosition(0));
    ComPtr<IMFSourceReader> reader;
    OK(MFCreateSourceReaderFromByteStream(file.Get(), nullptr, &reader));
    PROPVARIANT span = {};
    OK(reader->GetPresentationAttribute(MF_SOURCE_READER_MEDIASOURCE, MF_PD_DURATION, &span));
    REQUIRE(span.vt == VT_UI8 && span.uhVal.QuadPart > 0 && span.uhVal.QuadPart <= MAXLONGLONG);
    const LONGLONG duration = span.uhVal.QuadPart;
    PropVariantClear(&span);
    Track tracks[2];
    DWORD count = 0;
    for (;; ++count) {
        ComPtr<IMFMediaType> original, target, actual;
        HRESULT status = reader->GetNativeMediaType(count, 0, &original);
        if (status == MF_E_INVALIDSTREAMNUMBER) break;
        OK(status);
        REQUIRE(count < 2);
        GUID major, codec;
        OK(original->GetGUID(MF_MT_MAJOR_TYPE, &major));
        OK(original->GetGUID(MF_MT_SUBTYPE, &codec));
        Track& t = tracks[count];
        t.video = major == MFMediaType_Video;
        REQUIRE(t.video ? codec == MFVideoFormat_H264 :
                (major == MFMediaType_Audio && codec == MFAudioFormat_AAC));
        REQUIRE(!count || t.video != tracks[0].video);
        OK(reader->SetStreamSelection(count, TRUE));
        OK(MFCreateMediaType(&target));
        OK(target->SetGUID(MF_MT_MAJOR_TYPE, major));
        OK(target->SetGUID(MF_MT_SUBTYPE, t.video ? MFVideoFormat_NV12 : MFAudioFormat_PCM));
        OK(reader->SetCurrentMediaType(count, nullptr, target.Get()));
        OK(reader->GetCurrentMediaType(count, &actual));
        if (t.video) {
            OK(MFGetAttributeSize(actual.Get(), MF_MT_FRAME_SIZE, &t.width, &t.height));
            REQUIRE(t.width && t.height && t.width <= 4096 && t.height <= 4096);
        } else {
            OK(actual->GetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, &t.rate));
            OK(actual->GetUINT32(MF_MT_AUDIO_NUM_CHANNELS, &t.channels));
            REQUIRE(t.rate && t.channels);
        }
    }
    REQUIRE(count > 0);
    const LONGLONG second = 10000000;
    // Process short files fully. For a long capture, inspect both ends within a fixed budget.
    const bool seek = duration > 4*second;
    for (unsigned pass = 0; pass <= unsigned(seek); ++pass) {
        if (pass) {
            PROPVARIANT position = {};
            position.vt = VT_I8;
            position.hVal.QuadPart = duration-second;
            OK(reader->SetCurrentPosition(GUID_NULL, position));
        }
        bool done[2] = {};
        DWORD pending = count;
        while (pending) {
            ComPtr<IMFSample> sample;
            DWORD stream = 0, flags = 0, size = 0;
            LONGLONG at = 0;
            OK(reader->ReadSample(MF_SOURCE_READER_ANY_STREAM, 0, &stream, &flags, &at, &sample));
            REQUIRE(stream < count && !(flags & (MF_SOURCE_READERF_ERROR | MF_SOURCE_READERF_NEWSTREAM)));
            Track& t = tracks[stream];
            if (sample) {
                OK(sample->GetTotalLength(&size));
                REQUIRE(size && at >= -second);
                if (!t.samples++) t.first = at;
                t.last = at;
            }
            if (!done[stream] && ((flags & MF_SOURCE_READERF_ENDOFSTREAM) ||
                                  (seek && !pass && sample && at >= second))) {
                done[stream] = true;
                --pending;
            }
        }
    }
    for (DWORD i=0; i<count; ++i) {
        const auto& t = tracks[i];
        REQUIRE(t.samples && t.first < second && t.last >= t.first && t.last >= duration-second);
    }
    printf("{\"ms\":%lld,\"seek\":%s,\"tracks\":[", duration/10000, seek?"true":"false");
    for (DWORD i=0; i<count; ++i) {
        const auto& t = tracks[i];
        printf("%s{\"codec\":\"%s\",\"samples\":%u,\"first_ms\":%lld,\"last_ms\":%lld,"
               "\"width\":%u,\"height\":%u,\"rate\":%u,\"channels\":%u}",i?",":"",
               t.video?"H264":"AAC",t.samples,t.first/10000,t.last/10000,t.width,t.height,t.rate,t.channels);
    }
    puts("]}");
    return 0;
}

static bool is_local_regular_file(const wchar_t* path) {
    if (!path) return false;
    const wchar_t drive = path[0];
    const bool ascii_letter = (drive >= L'A' && drive <= L'Z') || (drive >= L'a' && drive <= L'z');
    if (!ascii_letter || path[1] != L':' || path[2] != L'\\' || path[3] == L'\0') return false;
    const wchar_t root[4] = { drive, L':', L'\\', L'\0' };
    const UINT drive_type = GetDriveTypeW(root);
    if (drive_type != DRIVE_FIXED && drive_type != DRIVE_REMOVABLE && drive_type != DRIVE_RAMDISK) return false;
    const DWORD attrs = GetFileAttributesW(path);
    if (attrs == INVALID_FILE_ATTRIBUTES) return false;
    if (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) return false;
    return true;
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 2 || !is_local_regular_file(argv[1])) return 1;
    OK(CoInitializeEx(nullptr, COINIT_MULTITHREADED));
    OK(MFStartup(MF_VERSION));
    int status = inspect(argv[1]);
    MFShutdown();
    CoUninitialize();
    return status;
}
