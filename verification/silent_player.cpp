// Lab only. Run our own muted Windows MediaPlayer with two zero-PCM local WAVs.
#include <windows.h>
#include <shobjidl_core.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Media.h>
#include <winrt/Windows.Media.Core.h>
#include <winrt/Windows.Media.Playback.h>
#include <winrt/Windows.Storage.h>
#include <cstdio>

using namespace winrt;
using namespace Windows::Media;
using namespace Windows::Media::Core;
using namespace Windows::Media::Playback;
using namespace Windows::Storage;

int wmain(int argc, wchar_t** argv) try {
    if (argc != 4) return 1;
    init_apartment(apartment_type::multi_threaded);
    check_hresult(SetCurrentProcessExplicitAppUserModelID(argv[1]));
    MediaPlayer player;
    player.AutoPlay(false);
    player.IsMuted(true);
    player.Volume(0.0);
    MediaPlaybackList list;
    for (int i=0; i<2; ++i) {
        auto file = StorageFile::GetFileFromPathAsync(argv[2+i]).get();
        MediaPlaybackItem item{ MediaSource::CreateFromStorageFile(file) };
        auto props = item.GetDisplayProperties();
        props.Type(MediaPlaybackType::Music);
        props.MusicProperties().Title(i ? L"Silence B" : L"Silence A");
        props.MusicProperties().TrackNumber(i+1);
        item.ApplyDisplayProperties(props);
        list.Items().Append(item);
    }
    player.Source(list);
    if (!player.IsMuted() || player.Volume()!=0.0) return 2;
    player.Play();
    auto session = player.PlaybackSession();
    while (true) {
        int cmd = getchar();
        if (cmd==EOF || cmd=='q') break;
        if (cmd!='s') continue;
        auto state = session.PlaybackState();
        printf("%u %d %lld %d\n",list.CurrentItemIndex(),
               state==MediaPlaybackState::Playing ? 1 : state==MediaPlaybackState::Paused ? 0 : -1,
               static_cast<long long>(session.Position().count()/10000),
               int(player.IsMuted() && player.Volume()==0.0));
        fflush(stdout);
    }
    player.Pause();
    player.Source(nullptr);
    player.Close();
    return 0;
} catch (hresult_error const& ex) {
    fprintf(stderr,"HRESULT %08x\n",unsigned(ex.code().value));
    return 3;
}
