"""Offline recount. Never import Desktop, open local profiles or load model files."""
from pathlib import Path
from hashlib import sha256
import gzip
import json
import re
import sys
from nacl.signing import VerifyKey

ROOT = Path(__file__).resolve().parents[1]
E = ROOT/"docs/desktop/evidence"
INDEX = E/"sha256.json"
PIN = "b614f3bc62a90ebc5279e1d1cf17d797e5bd2451848f205a3d26412eb7061b69"
R38_REVIEW_ADAPTER = "939969528d029173ec4f37d0c5c9563ea0f1abc40586cf4f8b92553e77116f9b"
R23_SOUND = "f8e5f22aae341a11e2ece045daa95b5f7b906e93270a8c75bac2d3ef30d7529e"
R39_DESK = "a5649a6473caf67e16af96be379083090236bbb2191c825378418980677ca23e"
F05_CHAT = "1b4862e656e6af1a62c44d42e633c3defa47002b0e84166418c092dff87751cc"
R40_INITIAL = "495ca9c5a4937ff5ac592d4785bc5ab38b4c8e38a3ba2e4c4fb90c7cb63f8c81"
R40_ACCEPTED_DESK = "819b18eaad4c9dd7bcea339a2a01ab5d3337215ddd99a3c9fe69ce3f6b5a6f96"
R40 = {"desk.py":"036f6d9a86e5093e00b863255ded1b0384549ec8225f74f8a87fac8ec67b73f5",
       "sound.py":"e7d498d3ab039501d54ee3d56ac8da92672ac9cc68a46755a4131bcc160f49ca",
       "indication.py":"e80ace64a9c7a2a0b0aebc7ead4e3b9c5d01d53fa611db4ba5abe0cae32581f7"}
DESKTOP31 = {
    "skynet/reminder_edit.py":"a425b7504548a2c2145decc36d0582400ae7f6edf23991eb2ee6f9b9112df5a1",
    "skynet/ui/card_events.py":"572ad32e523d9eec9eeab4759aac34f3b8877c9d5436e77fe7d1641e4011c5cf",
    "skynet/ui/__init__.py":"22fd30efcce2720654ecfa154ff496750f249649a334a2b89f49a5e5fdbb6289",
    "skynet/ui/compact.py":"85ff487edf3040d07c68a72f54994f5bd5936770b843f59bc3effb43884be425",
    "skynet/ui/coordinator.py":"5e7efa9c18928b58ae66f35fdd3efab1e94fc9cdc425b476214be5819a2de34c",
    "skynet/ui/desktop_shell.py":"48790c7682de62c9b3d508da5d7dee1f70c9c3ec7add205d73edfef8b6e6d30e",
    "skynet/ui/hotkey.py":"272b1357d156c7066bd1b08242cbcb3b0f2234e125ef374fc77de33d023e3ac6",
    "skynet/ui/icons.py":"07d1e359441826140478719f053f63ffd16c4b0d2096770393ace8f0b02e53ef",
    "skynet/ui/skynetvs.ico":"8fd6fb11da424e7ac514e637b9c461c1cf301bfa5e2eb12e07d31d3d93b971f0",
    "skynet/ui/orb/__init__.py":"2f69d1a9e6e8ad3f76aade00a45f972c74de29bba86ff055063fdfa777dfe0dc",
    "skynet/ui/orb/compact.frag":"157ee333c0a849d599e0f42d3d6d9000945b27375ab5874a53a57455760c36cb",
    "skynet/ui/orb/large.frag":"8d2da9794e668ffe065c16c86e9323b0161c3a8263d852aae2fb59e998bddb36",
    "skynet/ui/orb/layers.py":"d3919bf4e16be4fcc82e0e2bbe15199dd4c41c6a3b0b029ca1e907e33ffc5cdd",
    "skynet/ui/orb/motion.py":"b0e29e13b26f952a73af8e92744a996697d27113bcad341c0a8c0ee9f36ff44a",
    "skynet/ui/orb/orb.py":"c1894510f93e1d4a62b1f99d3020e4d2229d09dd58a27a0ac5253297e7327c7c",
    "skynet/ui/orb/volume.py":"4070968bf6fab0bb7f6ef3fc62111704006e36279973098342628f4e2d0ac7c3",
    "skynet/ui/pages.py":"815b9d8da8935ba0856c67f244398aeed77c51ebc670f1962bd02929c924399c",
    "skynet/ui/service.py":"c4b732f76842fbf4e1bc298c3ed17c375307bd4fa5edc9aa5aa1c54a098c122c",
    "skynet/ui/state.py":"1b815aacc87134c662706195327c06d183594bd96fca48ca848e68947b4b632d",
    "skynet/ui/theme.py":"6eee9dd3d66be8ca8b2925d17b845e87fd4ec58d11892e4e624705374a740bad",
    "skynet/ui/window.py":"b453d7a6f657802f0e4d6293e613e7aad9053a9580b4759788fa7707bfe84811",
    "skynet/ui_lab.py":"6784a5fd2c4d9171ad02439869f87ac1ceb6021169824f610bb6ecc5b06990ab",
}
NLU_V2 = {
    "skynet/nlu/__init__.py":"26666e8979dd45942ba826aa34efc026bf362b106b8ffd3eb9520a03037cda84",
    "skynet/nlu/app_atlas.py":"057222395514260cde534e35b5c076a3f041cd00e8a2d90fcc9ec63ac1c644cf",
    "skynet/nlu/app_atlas_data.json":"cc6a418248abca6bc264f7a8f3fd867681ea74488b0fe1e42df3e12a498ed1cb",
    "skynet/nlu/asr_heal.py":"6b23bd82dc831401b8e7c28a7c3f2e87c44483bb2aa729dfde14e262325c73c8",
    "skynet/nlu/chains_v2.py":"60ba334dd9e35cc5ae204f41c8edf7950e1bf6a22952691b63e967e9f82a7b95",
    "skynet/nlu/cognitive_core_v2.py":"3c2d5d0358d0ae4fc6782a8a89ecd9fc25a0bdced0b11017eb55b51f597b0170",
    "skynet/nlu/cognitive_memory_v2.py":"81c484df23e17d1e6efcacf9ce2fa24960453a72f007553c4223bfafdece383f",
    "skynet/nlu/context_v2.py":"fe330a6b6f86f97486326e74d2b76c1535e08eee7665bce49885a48973b94ee1",
    "skynet/nlu/devtunnel_v2.py":"26f21eee52f46c049a7c043063f80e5c467b19a169b57e7dfd7979a233fcc4f1",
    "skynet/nlu/lesson_export_v2.py":"5507ae0a930ecf461553713cf215f9df43afdbf26c7c496cefb8877f74f0ea7f",
    "skynet/nlu/model_v2.py":"9c28ebbc7223b8b38d35cd41fc00a71daaf8fc80c1f08c92b1bf1117adfbea91",
    "skynet/nlu/morphology.py":"214568c4671307bb17ea05b2a5622d85b10ca33436cc02cb3b3dcb64738eb6d4",
    "skynet/nlu/reply_variants_v2.py":"76bf005c176689918fd9cc46782e6644a5cbbf9de2f2fb65461fcab5b779b4b6",
    "skynet/nlu/scenarios_v2.py":"d1e8c59ae407df0a4fcf21801abd89152f841b2c040472b08ca2e6d036eeaa89",
    "skynet/nlu/self_diag_v2.py":"b55180b774c33a203485d7da662d67f3d7cce0972218feb9df7dbe2ce0c6e265",
    "skynet/nlu/skynet_seed_curriculum_v2.py":"f4c3ca3d815645f31a8a4c3478e3b700ca79e430e4ad1f6f56f43e36ea3f20b8",
    "skynet/nlu/skynet_seed_tokenizer_v2.py":"ab56c0156672aefaaa049380e0dd785d66ba12cf44522336ab5b6976862e4a60",
    "skynet/nlu/skynet_seed_v2.py":"e7be078eeec90b35ab0462e5f183a90b03ab1e2d49ae7c1469b686b0e9e2b019",
    "skynet/nlu/speaker_id_v2.py":"0b45f697bf75cbf8d2d8305b4ff680cd0c4356d038d9680113eb48d3df1502a5",
    "skynet/nlu/stt_local_v2.py":"d4fcf1687daf2b67ed06090c60502274758d00ef85d2672d850bb4344748ca64",
    "skynet/nlu/tts_local_v2.py":"12f2c244c21ba442adbddf76ffa08e525b3fd6e45362a3055c58bf896eb458b3",
    "skynet/nlu/tts_norm_ru.py":"6407c2d0bb79a174fd8d0dd37f8faeb278472dfc47b6d6a28d55e090dca8c31d",
    "skynet/nlu/vram_governor_v2.py":"9b7c76d6b0fb21ee0fd7aafe1d447696099ff2d0c0c0ff25fc18456f92dcc160",
    "skynet/nlu/web_grounding_v2.py":"d1a291e9f39759b83b37d4b6811e2ba857c96152e838c3ac834310c3d1c8c5fe",
    "skynet/nlu/weights_v2.json":"d19babd3962fb690cae7b0702d479057b690cbb08f157fb3cf5cbef2593667ee",
}


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def read(p):
    data = p.read_bytes()
    return json.loads(gzip.decompress(data) if p.suffix==".gz" else data)


def files(folder):
    return [p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts]


def inventory():
    active = [ROOT/"sv.py",ROOT/"docs/project/backlog.md",ROOT/"docs/project/README.md"]
    for folder in ("src","ops","verification","docs/desktop"):
        active.extend(files(ROOT/folder))
    return {p.relative_to(ROOT).as_posix():sha(p) for p in active if p!=INDEX}


def package():
    d = E/"package"
    check(sha(d/"test.pub")==PIN,"pin")
    key = VerifyKey((d/"test.pub").read_bytes())
    raw = key.verify((d/"manifest.json").read_bytes(),(d/"manifest.sig").read_bytes())
    m = json.loads(raw)
    check(m["channel"]=="local-test" and m["schema"]==1 and len(m["files"])==754,"package")
    keys = ROOT/"src/skynet/corpus_keys.json"
    corpus = ROOT/"verification/intents.json"
    terms = {" ".join(t.lower().replace("ё","е").split()) for row in read(corpus)["intents"] for t in row["examples"]}
    check(len(terms)==798 and m["files"]["_internal/skynet/corpus_keys.json"]==sha(keys)
          and read(keys)==dict(corpus=sha(corpus),keys=sorted(sha256(t.encode()).hexdigest() for t in terms)),
          "example exclusions")
    check(m["files"]["assets/media_check.exe"]=="001007d9ec304dfc30c0277ff91170d1d6968a6a785c31a2774dbdbf7afc66c9"
          and read(ROOT/"src/skynet/resources.json")["inspector"]["sha256"]==
          "38c84be55278e7ee1e14be06fbb4d9b43ae3ecbbe953c67eefe653d365436219","inspector pin")
    check(m["files"]["_internal/skynet/vosk_ru.json"]==sha(ROOT/"src/skynet/vosk_ru.json")
          and not any("model_large" in name or "vosk-packs" in name for name in m["files"]),"external pack")
    root = ROOT/"src"
    sources = {f.relative_to(root).as_posix():sha(f) for f in files(root)}
    # build49 predates R38 and R23. Undo only the pinned changes for the signed comparison.
    adapter = "skynet/win32.py"
    current = (root/adapter).read_bytes()
    final_check = (b"    if number==16:  # WM_CLOSE: the HWND can change owners inside identity() or claim().\n"
                   b"        pid = w.DWORD()\n"
                   b'        check(u.GetWindowThreadProcessId(PTR(target[0]),c.byref(pid)) and pid.value==target[1],"window_changed")\n')
    check(current.count(final_check)==1 and sources[adapter]==
          "1924fc77af0b62e2a80816e83ceb60e2725029c37a7e5eac1e26d03e625ad8ca","R38 final PID")
    reviewed = current.replace(final_check,b"",1)
    addition = (b"        # The HWND can change owners while the close guard reads the caption or focus.\n"
                b'        check(same(target),"window_changed")\n')
    check(reviewed.count(addition)==1 and sha256(reviewed).hexdigest()==R38_REVIEW_ADAPTER,"R38 review")
    sources[adapter] = sha256(reviewed.replace(addition,b"",1)).hexdigest()
    # Pin both sides of each source-only change. R23 and R39 retain their own inputs.
    signed = m["sources"]
    changes = {name:(signed.get(name),sources.get(name)) for name in signed.keys() | sources.keys()
               if signed.get(name)!=sources.get(name)}
    check(changes=={
        "skynet/applications.py":("ed95d0dce9d94ee16ddf9f2be029d27686eec38b8d3fcbab20ddb77433805a75",
                                  "4a321495018265efb5d696fb8f4b6495519ee208177cd7ca5b8f426c3562513a"),
        "skynet/assets.py":("764c158c194fb5b044bdb98e899acb6616a7b593781be3ef35104f0e9b4b5b71",
                            "233af1534a69e7c73d4f98fe22b8345d19d06b6aeeb7646a9418d4d9a88a18e0"),
        "skynet/background.py":("6d2fd9790b2cb5dcff00ba82980f7e3c4a7c9ef89bf3f80f8c076eccc7310649",
                                "25a2b73a1bf0b3a4edbd0857410b42a428f2cc4fbf6b3fe4098c5612041a44d5"),
        "skynet/civil.py":("a43be7398c9ae7697982ccec2f82a29fdf8929280e167a961aa6b32b6c623ae0",
                           "4ef9e6398ade29bcad9ee3e0e2bb83c0153faf411f0a79bfd0248ebe7b29462c"),
        "skynet/dialogue.py":("41474370b49245ae1d1a5aba8677cc56a44123e831ab8ea9733c3b4b67bc8e38",
                              "880092935c15c8240663220e1365db5133b8843af1280cad6f2805522ca738e1"),
        "skynet/host.py":("c25e8d1ed55464b8b271ae863cad60f490ca5bd398faa3479cc1ea62d91e3bf5",
                          "9a65fa6204572e638e4751a8721afe6a1ec0c0290e27058b1262a2ec0a52ca76"),
        "skynet/intents.py":("0af7a8e7521586e6f7b73d023837f341b3562cecfde2ea7e537f286cf4008bba",
                             "08a91335cc328175c857de61cecc540c572762dff06c6d42dbabc9c1cc04e783"),
        "skynet/interface.py":("0f778eb2d5be7520291ebb8a0e3766562912e8d9dc4c3cc7b056312714113218",
                               "b2fcafd43a5a5f3476db636b5e403bc259b737b0b1ccc303a8924e52471b28b0"),
        "skynet/language.py":("665a1b570b2190990e402c7cd43bebd4696df8be2eaaa5be33725a9a0667e154",
                              "652793f01bf93e36cf2531298f4cf77d00b0a382e7414055c98b96b81498a1ae"),
        "skynet/music.py":("598b9185c40cc27a5b037d13f37bb239091bd147eae97ec1ff8591223c651d5f",
                           "0b103f3ecef6acd4edd10fd0d8d63eefc470db65b751ebaad53f71492b85ac4e"),
        "skynet/responses.py":("6e2fdc4ee3d03ddb1ab95200cde5e90e31b1e6096637fa17107966c397923d68",
                               "695c6cec33c536b0a899c425a510448c76bb007cd5eed3e80f960b9f8ed8d416"),
        "skynet/voice.py":("5f6b031fd2d5a557580e4c0b7acce6f133ff05363db84be5456acaae43412a30",
                           "306ae58ad881075099e813c9a2ab0bb314c0369acece10c8eaa72b418af3f05c"),
        "skynet/chat.py":("45ba6136ca4f3d3b24c92baaff40d27d6416451c6f6d473490ca1209c5ab7777",
                          "c712f01dd83bf17002ad617242d9271fa50a8ead958c8fafe7d491ea948e5705"),
        "skynet/desk.py":("0556357f719dc4ab991a8b2ba3907f9156f17e66512d84e03878a715045e082b",
                          "033dbd64c5ffa437d72fcf64ec920cda5f9cf05d6dac80341393317e72f03691"),
        "skynet/main.py":("bd610c21f369692e427cece913b0407ac978e755c5fa1188a730ca157bd06e37",
                          "109aba75f8cf8ddd67138ac8c9913e35358f2b968cb4b7c5a0747c6f0920d50e"),
        "skynet/media_check.cpp":("23616d079c9e57d507847c091d503db6a8c219e8592382a70997dd56081f425e",
                                  "54be507a894112a610ba8ec0c6646734543fe6d54b56bb4439d8f084d043fe26"),
        "skynet/native.py":("480172cce750e13beb8702ee88e51a91e5a1f315623f8a81066cfef359899fe0",
                            "d4f52e9f6e47f9b9c29814160afce02470da50456c0194bb514ddc300e7da356"),
        "skynet/profile.py":("35999e4cb059c465be7f21fdf5f283a9695f03519699e6e14c4293a7ccb9c263",
                             "067a54f63e8ba943f01308b3228559b3be55a27e0ad71f7519a3b38fd5be3e33"),
        "skynet/recording.py":("643f02060da4de8c277105eff9edefdac4b81f14905c86028e8b7d49fca1c793",
                               "7520555036b3ebd9d63fa667054af587a7a224c1f081e1c35f4ae73d339b32a4"),
        "skynet/recycle.py":("e87c1ef8838c4361fb8536124b0907c63529ec338b08e155b79944e4b4044ffb",
                             "5b898a57db085e1de53528b93f0c4a9f77caadc1d8aa38f1e534042f390752f8"),
        "skynet/resources.json":("3a0eac8ab4af125f6e785430e96dfdb19e2c7d232abe38a1a04dd674242c737f",
                                 "18efcb4d33d0f3b56787e92c80490ac52e8f55d0c0af8493b420b77ad3bd11f9"),
        "skynet/snapshots.py":("29535548568afda8eb1271f1708cf7321e3b0732f5d16fb30fa6e11e17292aab",
                               "c171fdd6d6abb7c0e125fc15417ce71711fc8f76bd596142f39f3413e1af43f7"),
        "skynet/sound.py":("37000069aeb5f986449c5b9d931b51b8f8bf56348f571c864d428e45a4266fba",
                           "c70b0ef966388acaaf051357e7f8f01352f5175f50cb3d584c5e6c8b3554dbb0"),
        "skynet/teaching.py":("abac314cf76c9dafd359104f0fe9cae5faf6d5f742da93ba5aa615cb50665f3f",
                              "a67fefd8eb7603a357deab74615127fe9b5cd85c49aecdd84c67647fdfdb6d01"),
        "skynet/transfer.py":("698a3025b51bb5f05056cc3973c1d4514dcf15e1da918a5484626af2343be79d",
                              "3ade9be9f18b1a9c1b93a5ebea58b6195a6725bfe2835ef8fc0b413ccd6b9c2c"),
        "skynet/vosk_pack.py":("887c4d313f56d2e89aed775f6e4be6ec4d8c4dca7ea0c8da1890e997e53001a5",
                               "c7586b87a99b92481c3b34fd3a63f574678ff30782d6edf3b0354d171e1bec35"),
        "skynet/ducking.py":(None,"39cb7d5c21b240f9aeddeda7a8e95ec7f5ce730994522e83a4b8d0898acdcca5"),
        "skynet/indication.py":(None,R40["indication.py"]),
        "skynet/lab_release.py":(None,"4824d49b06595bad02d44fad1d8413023941d6679f3eea514ffdff3f133ad649"),
        "skynet/lab_runtime.py":(None,"eb948136c65970b5e7b7363c4acfce454047c605ef779bdbd89345f3edd82329"),
        "skynet/lab_updates.py":(None,"59407a32b1e9e5d9f7bdc668a574f2816fdc040be3b3a34f9868e2e3e32d4f9f"),
        "skynet/media_phrases.py":(None,"8d5d6cc0e58449f4c3969c98a3ee2301b8fac50937c12b1eb8ea77929356557b"),
        "skynet/mp3_acm.py":(None,"ba1d5f8587a6addcda91d0d2b87c8d0a6759774d5103dd58a72444b44df34986"),
        **{name:(None,digest) for name,digest in DESKTOP31.items()},
        **{name:(None,digest) for name,digest in NLU_V2.items()},
    },"build49 sources")
    check(m["zip"]=="69beccea1dcce47983d914bca2f0516d7d36cb27791a7322f8ea9665258b5c78","zip identity")
    print("build49 signed inventory",len(signed),"sources (before R38, R23, F05, F06, R39, R40 and I06),",
          len(m["files"]),"members. Current source differs from EXE")
    desktop_state(changes)


def desktop_state(changes):
    data = read(E/"desktop-state.json")
    context = read(E/"chat-context.json")
    cleanup = read(E/"settings-cleanup.json")
    desk = "3b4bb91c81d6ccc57e7e9fdec877d95b6acfc854129a0266a2a7186e852f6981"
    driver = "c284b5570364d26eca9b12af164be1c24e46cf85443e6d250b34e34cf2649585"
    previous = "94ffb2b24434ddb20ed291a9795956516af66f7947088d84ba837b2729b40004"
    original,_ = changes["skynet/chat.py"]
    check(data["base"]=="737c5f0b745a586d09331b66f694f3f858a5d999" and
          data["sources"]=={"src/skynet/chat.py":[original,previous],
                            "src/skynet/desk.py":[changes["skynet/desk.py"][0],desk]},"Qt source identity")
    check(context["base"]=="f12154557b5e561eee7e53a94ca74d773336d914" and context["chat"]==[previous,F05_CHAT]
          and context["driver"]==driver
          and context["regression"]=={"F05":35,"F06":33},"F05 context inputs")
    # R39 read the recording feedback from the shared label.
    trials = (ROOT/"verification/settings_trials.py").read_bytes()
    check(cleanup["base"]=="31172d639272b78d151e1e1a974dc1ac77487697" and cleanup["qt"]=="6.8.3"
          and cleanup["desk"]==[desk,R39_DESK]
          and cleanup["driver"]==[driver,sha(ROOT/"verification/chat_context.py")]
          and trials.count(b"view.recording_saved")==1
          and cleanup["trials"]==sha256(trials.replace(b"view.recording_saved",b"view.state")).hexdigest()
          and cleanup["regression"]==context["regression"],"R39 inputs")
    failed = dict(create="clean",collision="preserved",write="left",flush="left",fsync="left",
                  replace="left",locked="left",substitute="left")
    fixed = dict(failed,write="clean",flush="clean",fsync="clean",replace="clean",locked="reported",substitute="reported")
    for phase,row in (("before",failed),("after",fixed)):
        check(cleanup[phase]=={"Сохранить":row,"Применить":row},"R39 "+phase)
    repeat = dict(raw=dict(exit=3,completed=1),observe=dict(exit=3,completed=1,workers=[[1,1]]),
                  target=dict(exit=0,completed=4,workers=[[1,0]]*4),fixed=dict(exit=0,completed=4,views=[0]*4))
    check(cleanup["exercise"]=={"f1215455":repeat,"31172d63":repeat},"F05 repeated exercise")
    print("R39: 8 injected failures on each page. F05: four Qt runs per revision, no views retained")
    before,after = context["before"],context["after"]
    check(before.keys()==after.keys() and len(after)==19 and sum(before[k]==v for k,v in after.items())==8
          and before["after_cancel"]==after["after_cancel"]==["standalone",None],"F05 cancellation")
    for key,suffix in (("first_reply","A"),("second_reply","B"),("new_reply","C"),("after_close","close"),("retry","D")):
        check(before[key]==["answer-"+suffix,None] and after[key]==["ask-"+suffix,"answer-"+suffix],"F05 "+key)
    check(sum(v is True for v in after.values())==13,"F05 draft isolation")
    print("Qt F05 clarification 8/19 -> 19/19, regression F05 35/35, F06 33/33")
    for key,prior,total in (("F05",9,35),("F06",14,33)):
        rows = data["checks"][key]
        check(len(rows)==total and sum(pair[0] for pair in rows.values())==prior and
              all(type(a) is bool and b is True for a,b in rows.values()),key+" Qt comparison")
    before,after = data["before"],data["after"]
    plan = [True,True,True,1,192000]
    check(before["failed_turns"]==[[1,"technical_error"]]*3+[[1,"cancelled"]] and not after["failed_turns"]
          and data["checks"]["F05"]["restore_a"]==[False,True],"F05 failed sends and draft")
    check(before["save_settings"]["plan"]==after["apply_recording"]["plan"]==plan
          and after["save_settings"]["plan"]=="recording_disabled_or_busy"
          and before["apply_recording"]["sites"]==["test.example.org"] and not after["apply_recording"]["sites"]
          and after["apply_recording"]["disk"]["speed"]==100 and after["save_settings"]["disk"]["speed"]==96,
          "F06 independent settings")
    check(all(data["shell"][key] is True for key in ("isolated_pages","session_drafts","privileges_reset")),"Qt shell")
    def outcomes(rows):
        return [{k:v for k,v in row.items() if k not in ("elapsed","signal")} for row in rows]
    check(outcomes(data["capture_start"])==outcomes(read(E/"capture-start.json")["after"]),"F06 capture regression")
    print("Qt f1215455: F05 9/35 -> 35/35, F06 14/33 -> 33/33. 28 synthetic capture outcomes unchanged")


def continuity():
    result = read(E/"continuity.json")
    expected = [(21,"3325829f7c5c77fd817a176ebd6059dc6f28e164","93365f1efa861d3d025794f7a5ccd988a3193c8dad1ac4906995d33531c920f0",
                 "fb9e31c3b79c17a5cb279b46a2c7da25594dbad78431eb4a2ddb0437b0f3e5df",
                 "e2b465556c326ce07b4f4184c7a289ac65ed1546b4c37cea6ad22927874dbbce"),
                (22,"068073d5a756055008a261281492309004dd8092","958c0a9118ae80c2258fedfea7fba1ed666a4add4dfde43c7e236f970bc3a255",
                 "90177680bbd7835f5f42211b135a9ee1417e892b259775454d75122903226ed9",
                 "ad1f710b8cc8947163239d1fb9f63cbe23c92bed7172b80501c37abb69f4d2f5")]
    check(result["releases"]==[dict(version=v,revision=r,pin=p,zip=z,exe=e) for v,r,p,z,e in expected],
          "continuity inputs")
    check(result["format"]==[2,3] and result["reader"]=="newer_schema" and result["databases"]==5
          and result["unchanged_before_write"] is True and result["acknowledged"]==1 and
          result["speed"]==108 and result["disabled"]=="MUTE" and
          result["stable"]==["chat-089.json","format.db","import-089.json","settings.json"],"profile fixture")
    rows = result["rows"]
    check(len(rows)==4,"continuity phases")
    for i,(sender,receiver) in enumerate([(21,22),(22,21)]*2):
        late = i<3
        check(rows[i]==dict(sender=sender,receiver=receiver,cut=85 if late else 84,
              transition=dict(pre=["SUCCEEDED"]*(2+i)+["ARMED"],
                              post=["SUCCEEDED"]*(2+i)+["SUCCEEDED" if late else "UNKNOWN"],
                              exit=1,world_same=True,owner_locked=True),
              observed=dict(skills=["GREET"]*3 if i==0 else ["GREET",None,None],items=min(i+3,5),
                  revision=min(i+3,5),chat=[int(receiver==22),i+1],denied=i+1,
                  bodies=["звонок",*["чай","кофе","обед"][:i+1],"проверить почту 📝"],
                  blocked=None if late else "disabled_or_unresolved",alerts=0,unknown=not late,external=0)),"profile continuity "+str(i))
    print("one aged profile, four EXE starts, 3 reconciled, 1 unresolved, 10 replay denials")


def recovery():
    report = read(E/"recovery.json")
    doc = read(E/"package/manifest.json")
    check(report["revision"]=="84a19d90796722a84bea589e1b9da230b3b2c15d" and
          report["archives"]==["6d49b8d26f203315fcc9a3be24d48cb44d30197a4c8aa7077322ed4719e59212",doc["zip"]],
          "recovery inputs")
    check(report["retirement"]==["protected slot","protected slot","invalid retirement path",
                                  "slot changed","removed verified copy"],"retirement boundaries")
    check(report["damage"]==[doc["files"]["_internal/skynet/resources.json"],sha256(b"{}").hexdigest()],
          "damaged resource")
    fake = b"".join((12).to_bytes(4,"big")+t+b"test" for t in (b"ftyp",b"moov",b"mdat"))
    check(report["false_container"]==dict(code=1,error="ValueError: recording_decode",result=False,
                                          sha256=sha256(fake).hexdigest()),"negative EXE probe")
    rows = report["events"]
    a,b = (rows[i]["pair"][0] for i in (0,3))
    check(a!=b and all(re.fullmatch("slot-[0-9a-f]{12}",s) for s in (a,b)),"distinct slots")
    old = "25128f59aa785a3b9d196f670dff22d7b5aa6c102748a3bf5d56c76bde77798c"
    x,y,z = [a,None],[b,a],[a,b]
    expected = [
        ("initial",old,x),("concurrent","deployment busy",x),("before",81,x),("after",82,y),
        ("installed",doc["files"]["SkynetVS.exe"],y),("stale","stale rollback",y),
        ("wrong_key","untrusted test key",y),("extra_file","slot changed",y),
        ("invalid","invalid active marker",None),("damaged_active","slot changed",y),
        ("rollback",old,z),("replay","stale rollback",z),("damaged_previous","slot changed",z),
        ("different_sources","source mismatch",z),("recovered",old,z)]
    check(rows==[dict(event=e,result=r,pair=p) for e,r,p in expected],"recovery transitions")
    c = report["cycle"]
    history = [[k,"SUBMITTED"] for k in ("RESTART_SKYNETVS","EXIT_SKYNETVS")]
    check(c["process_exit"]==0 and c["history"]==history and
          c["rows"]==[dict(previous=history[:i],skill=k,speed=103,status=s,visible=False,
                           lesson=("LEARNED","GREET")[i])
                      for i,(k,s) in enumerate(history)],"recovered process")
    print("recovery",len(rows),"observations, 2 process interruptions, previous EXE restarted")


def lab_recheck():
    data = read(E/"lab-recheck.json")
    check(data["base"]=="3a20b3ad5d5f48c89fd0ee323af28839db283111" and
          data["tree"]=="4947e59d735f911080a7beebab27e072a9be38ff" and
          data["archive"]==read(E/"package/manifest.json")["zip"] and
          data["corpus"]==sha(ROOT/"verification/intents.json")==
          "b1e5bf8e7d29ed58a3f9d27dfcc09b20e4f072b62f5a3b67595509936effe413","lab identity")
    allowed = {"text-ns.json":r"\d+", "capture-end.json":r"\d+/(elapsed|signal/0)",
               "capture-start.json":r"(before|after/\d+)/(elapsed|signal/0)",
               "exe.json":r"synthesis/ruslan|waveforms/ruslan/frames|roundtrip/0/2|standby/trials/\d+/elapsed_ms"}
    fixed = {"contracts.json.gz","runtime.json.gz","migration.json","recycle.json","snapshots.json",
             "playback.json","disputes.json","cycle.json","contents.json","forms.json","acoustics.json"}
    check(data["streams"].keys()==fixed|allowed.keys(),"lab streams")
    for name,row in data["streams"].items():
        result = read(E/name)
        seen = set()
        for path,value in row["diff"]:
            key = "/".join(map(str,path))
            check(name in allowed and re.fullmatch(allowed[name],key) and key not in seen and
                  type(value) is int and value>0,"unexpected replay difference")
            seen.add(key)
            parent = result
            for part in path[:-1]:
                parent = parent[part]
            check(parent[path[-1]]!=value,"empty difference")
            parent[path[-1]] = value
        canonical = json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
        check(sha256(canonical).hexdigest()==row["sha256"],"reconstructed "+name)
        if name=="capture-start.json":
            capture_start(result)
        if name=="capture-end.json":
            capture_end(result)
        if name=="text-ns.json":
            check(len(result)==120 and sorted(result)[113]==7991000,"text p95 ns")
    print("Lab recheck: 11 identical JSON streams, 4 with timing or waveform differences")


def task_register(text):
    """Check traceability without importing the app or connecting to Windows."""
    from collections import Counter
    from graphlib import TopologicalSorter

    project = ROOT/"docs/project"
    labels = {g["intent"] for g in read(ROOT/"verification/intents.json")["intents"]}
    sections = re.split(r"^## [12]\. .*?$",text,flags=re.M)
    check(len(sections)==3,"two task categories")
    ids,covered,counts = {},set(),[]
    for number,section in enumerate(sections[1:],1):
        start = len(ids)
        for line in section.splitlines():
            if not line.startswith("|") or line.startswith(("| ID |","|---")):
                continue
            fields = [cell.strip() for cell in line.strip("|").split("|")]
            check(len(fields)==9 and all(fields),"task fields")
            uid,rank,issue,parts,status,proof,fix,done,deps = fields
            check(re.fullmatch(r"[RIF]\d{2,}",uid) and uid not in ids,"task identity")
            check(uid[0] in ("RF" if number==1 else "IF"),"task category")
            check(re.fullmatch(r"P[0-3]/[КВСН]",rank),"priority and severity")
            link = re.fullmatch(r"\[[^\]]+\]\(([^)]+)\)",proof)
            check(link is not None,"task reference")
            target = (project/link[1]).resolve()
            check(target.is_relative_to(ROOT) and target.is_file(),"missing evidence "+uid)
            ids[uid] = set() if deps=="—" else set(deps.split(", "))
            if number==1:
                covered.update(labels.intersection(parts.split(", ")))
        counts.append(len(ids)-start)
    check(counts[0] and counts[1] and covered==labels and len(covered)==51,"recovery scope")
    check(all(f"F{i:02}" in ids for i in range(1,7)),"original backlog")
    check(all(deps<=ids.keys() for deps in ids.values()),"unknown dependency")
    check(len(list(TopologicalSorter(ids).static_order()))==len(ids),"task graph")
    states = re.findall(r"^\| [A-Z_]+ \| \d+/\d+ \| ([^|]+) \|",
                        (E.parent/"parity.md").read_text("utf8"),re.M)
    check(Counter(states)=={"опыт":26,"часть":17,"передано":4,"код":2,"неясно":1,"отказ":1},
          "compare parity with handoff")
    print("Task register: recovery",counts[0],"further work",counts[1],"classes",len(covered))


def project_context():
    """Validate project map, manifest.json coverage, Markdown links and doc budgets."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("skynet_ops_context",ROOT/"ops/context.py")
    check(spec is not None and spec.loader is not None,"context router loader")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ok,errors = mod.validate_project_context(ROOT)
    check(ok,"project context: " + "; ".join(errors[:5]))
    data = mod._load_manifest(ROOT)
    print("Project context:",len(data["domains"]),"domains,",len(data.get("frozen_paths_14",[])),"frozen paths, 0 issues")


def language():
    train = read(E/"training.json")
    for key,name in (("trainer","ops/fit.py"),("corpus","verification/intents.json"),
                     ("recipe","verification/nlu_recipe.json")):
        check(sha(ROOT/name)==train[key],key)
    check(train["sha256"]==read(ROOT/"src/skynet/resources.json")["nlu"]["sha256"]
          and train["export_max_abs_error"]<1e-8,"candidate")
    groups = read(ROOT/"verification/intents.json")["intents"]
    labels = [g["intent"] for g in groups]
    expected = [(g["intent"],i) for g in groups for i in range(len(g["examples"]))]
    matrix = read(E/"contracts.json.gz")["matrix"]
    check([(r[0],r[1]) for r in matrix]==expected and len(matrix)==799,"matrix")
    routes = {r[0] for r in matrix if r[4]==r[0]}
    check(set(labels)==routes and len(routes)==51,"coverage")
    registry = (E.parent/"parity.md").read_text("utf8")
    check(re.findall(r"^\| ([A-Z_]+) \|",registry,re.M)==labels,"parity")
    counts = re.findall(r"^\| ([A-Z_]+) \| (\d+)/(\d+) \|",registry,re.M)
    check(counts==[(label,str(sum(row[0]==label==row[4] for row in matrix)),
                    str(sum(row[0]==label for row in matrix))) for label in labels],"row counts")
    hit = sum(r[0]==r[2] for r in matrix)
    direct = sum(r[0]==r[4] for r in matrix)
    denied = sum(r[4]=="DENY" for r in matrix)
    check((hit,direct,denied)==(790,476,323) and train["fit_top1"]==hit,"fit and route")
    folded = read(E/"grouped.json.gz")
    check(sorted(r[1] for r in folded)==list(range(798)),"fold completeness")
    positions = {}
    seen = {}
    for g in groups:
        utterances = {" ".join(t.lower().replace("ё","е").split()).removesuffix(".") for t in g["examples"]}
        for i,s in enumerate(sorted(utterances,key=lambda t:sha256(t.encode()).digest())):
            positions[len(positions)] = (seen.setdefault(s,i%3),g["intent"])
    check(all(positions[i]==(fold,y) and prediction in routes and 0<=p<=1
              for fold,i,y,prediction,p in folded),"fold identities")
    score = sum(y==p for _,_,y,p,_ in folded)
    check(score==627,"folds")
    print("classes",len(routes),"fit",hit,"/ 799, direct",direct,"denied",denied,"grouped",score,"/ 798")


def pcm_stats(row,rate):
    return row["rate"]==rate and 0<row["peak"]<=32768 and 0<row["frames"]<=rate*180


def media_report(data):
    cases = {"tone.m4a":(["AAC"],2005),"video.mp4":(["H264"],2000),"both.mp4":(["AAC","H264"],6207)}
    check(data.keys()==cases.keys(),"fixtures")
    for name,(expected,ms) in cases.items():
        report = data[name]
        check(report["seek"]==(ms>4000) and report["ms"]==ms
              and sorted(s["codec"] for s in report["tracks"])==expected,"media scope")
        for t in report["tracks"]:
            check(t["samples"]>0 and t["first_ms"]==0 and ms-1000<=t["last_ms"]<=ms,"media span")
            if t["codec"]=="AAC":
                check(t["channels"]==2 and t["rate"]==48000,"decoded PCM")
            else:
                check(t["width"]==320 and t["height"]==192,"decoded frames")


def export_checks(report):
    check(report["producer"]=="fixture copy on EOF" and report["consents"]==1,"export fixture")
    check(report["crashes"]==[
        ["copy",81,"UNKNOWN",128,False,"disabled_or_unresolved"],
        ["observe",82,"UNKNOWN",0,True,"disabled_or_unresolved"]],"crash outcomes")
    check(report["background"]==report["crashes"],"background cuts")
    expected = [
        ("finish m4a","verified"),("finish mp4","verified"),("no selection","select_completed_recording"),
        ("cancel","stale"),("changed selection","stale_target"),("withdraw folder","stale_target"),
        ("changed directory","stale_target"),("race","stale_target"),("existing","export_destination"),
        ("wrong suffix","export_destination"),("reserved","export_destination"),
        ("traversal","export_destination"),("outside","export_destination"),("write fault","executor_exception"),
        ("unresolved","disabled_or_unresolved"),("explicit retry","verified"),
        ("consumed selection","select_completed_recording"),("silent","verified"),("same metadata","executor_exception"),
        ("changed bytes","recording_changed"),("damaged receipt","recording_entry"),
        ("bad streams","verification_not_accepted")]
    answers = []
    for case,code in expected:
        state = ("SUCCEEDED" if code=="verified" else "UNKNOWN"
                 if code in ("executor_exception","verification_not_accepted") else "DENIED")
        replay = "DENIED" if state!="DENIED" or code in ("stale","stale_target") else None
        answers.append([case,state,code,replay])
    check(report["events"]==answers,"export decisions")
    stop = ["STOP_RECORDING","SUCCEEDED"]
    ok = ["EXPORT_RECORDING","SUCCEEDED"]
    seen = ["EXPORT_RECORDING","REVIEWED"]
    check(report["operations"]==[stop,stop,seen,seen,seen,seen,seen,ok,ok,ok,seen,["STOP_RECORDING","UNKNOWN"]],
          "recording journal")
    copies = report["copies"]
    check([x[0] for x in copies]==["tone.m4a","both.mp4","video.mp4"],"export set")
    containers = read(E/"exe.json")["containers"]
    for name,size,checksum,ms in copies:
        check(size>32 and re.fullmatch("[a-f0-9]{64}",checksum) and ms==containers[name]["ms"],"copy")
    check(copies[0][2]==read(E/"experience.json")["recording"]["export_sha"],"independent copy")
    print("3 decoded copies after reopen, 4 process exits,",len(answers),"recording decisions")


def capture_checks(data):
    check(data["invalid"]==["recording_decode","recording_streams","recording_streams","recording_mode"]
          and data["changed"] and data["enabled_mentions"]==105 and
          data["streams"]==read(E/"exe.json")["containers"]["tone.m4a"]
          and re.fullmatch("[0-9a-f]{64}",data["export_sha"]),"export contract")
    scopes = data["scopes"]
    commands = [(1,0,0),(1,1,0),(1,0,1),(1,1,1),(0,1,0),(0,0,1),(0,1,1)]
    check(len(scopes["negative"])==10 and all(r[1]=="DENIED" for r in scopes["negative"]),"unsafe request")
    rows = scopes["rows"]
    check(len(rows)==28 and len(set(r[0] for r in rows))==7,"source combinations")
    for i,(text,mic,loop,status,plan) in enumerate(rows):
        expect = list(map(bool,commands[i%7]))
        ok = (not expect[1] or mic) and (not expect[2] or loop)
        check(text==rows[i%7][0] and (mic,loop)==(i//14==1,i//7%2==1) and
              (status,plan)==(("ASK",expect) if ok else ("DENIED",None)),"scope escalation")


def scope():
    from urllib.parse import quote_plus
    d = read(E/"experience.json")["scope"]
    check(d["base"]=="2dec066720eb2fbcc47a76d1404cb5661bdad37e" and
          d["legacy"]["revision"]=="069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba" and
          d["legacy"]["source"]=="c2c62bc0bc15016ed4bbb92a8a4b9179521268ac1751f73ce4b18d00256063cd",
          "query baselines")
    topic = "обучение помощника"
    old = d["legacy"]["rows"]
    check(len(old)==11 and [r[1] for r in old]==[topic,topic,None,None,"c++ & qt","напоминание про сыр",
          "запись экрана","мой телефон",topic,None,None] and [r[2] for r in old]==[None]*9+["котики",None],
          "legacy slots")
    for stage in ("previous","current"):
        rows = d[stage]["channels"]
        check([r[:2] for r in rows]==[[t,ch] for t,_,_ in old for ch in ("text","voice")],"channel pairs")
        if stage=="previous":
            check(all(r[4]=="режим обучения" for r in rows[:8]),"topic collision")
        else:
            for i,(_,ch,status,code,draft,query) in enumerate(rows):
                j = i//2
                if j in (0,1,2,4):
                    check((status,code,draft,query)==("ASK","ask_provider",None,"C++ & Qt" if j==4 else topic),
                          "missing provider")
                elif j in (5,6):
                    check(status=="ANSWER" and not draft,"local route")
                elif j in (8,9):
                    check(code=="windows" and status=="ASK" and not draft,"explicit site")
                else:
                    check(draft==("громче" if j==10 else None) and status in {"DENIED","IGNORED","DRAFT"},
                          "review only")
    material = json.dumps(d["materials"],sort_keys=True,ensure_ascii=False).encode()
    check(sha256(material).hexdigest()=="319eb8152126e43def5a789441d71fc92b58f70016f6682b8b0ea5418ad4d0d8",
          "topic materials")
    previous,scoped,current,off = (d["previous"]["ranked"],d["scope_only"],
                                   d["current"]["ranked"],d["current"]["plain"])
    queries = [["SEARCH_WEB",i] for i in [0,1,3,4,5,6,7,8,9]]
    for trial,counts in [(previous,[74,103,17,7,46]),(scoped,[0,92,17,7,43]),
                         (current,[0,0,0,5,42]),(off,[0,0,0,2,0])]:
        keys = ["scope","other","new","everyday"]
        check([len(trial[k]) for k in keys]==[144,192,48,12] and
              [sum(bool(v) for _,v in trial[k]) for k in keys]+[len(trial["drafts"])]==counts and
              all(goal==actual for goal,i,actual in trial["drafts"]),"model comparison")
        check(trial["questions"]==([] if trial is previous else queries) and
              trial["mentions"]==["RECORDING_MENTION"]*2+["DENY"]*103,"routing controls")
    check(current["other"]==[["DENY",None]]*192 and current["new"]==[["DENY",None]]*48 and
          [r for r in previous["drafts"] if r not in current["drafts"]]==[
              ["VOLUME_UP",6,"VOLUME_UP"],["MUSIC_RESTART",7,"MUSIC_RESTART"],
              ["SYSTEM_STATUS",7,"SYSTEM_STATUS"],["TIMER_STATUS",2,"TIMER_STATUS"]] and
          [i for i,(before,after) in enumerate(zip(previous["everyday"],current["everyday"]))
           if before[1] and not after[1]]==[3,4],"lost and declined drafts")
    names = next(g["examples"] for g in read(ROOT/"verification/intents.json")["intents"]
                 if g["intent"]=="SEARCH_WEB")
    check(d["guards"]["previews"]==[[names[i],"https://www.google.com/search?q="+quote_plus(names[i].split(" ",1)[1])]
                                     for _,i in queries],"explicit web choice")
    late = "expired_or_untrusted"
    denied = d["guards"]["denied"]
    check(len({t for t,_ in denied})==32 and [code for _,code in denied]==
          ["provider_reply"]*7+["not_confirmation",late,late,late,"stale_target","network_disabled",
          late,late,"stale_target","provider_reply","disabled_or_unresolved"]+["unsupported"]*13+["reserved_phrase"],
          "provider controls")
    dest = "https://www.youtube.com/results?search_query="+quote_plus(topic)
    for origin in ("source","exe"):
        result = read(E/(origin+".json"))["provider"]
        check([t for t,k in result["audio"] if re.fullmatch("[0-9a-f]{64}",k)]==["найди "+topic,"гугл"]
              and len(result["audio"])==2 and result["dialogs"]==[
                  f"Поиск · «{topic}» · нужно выбрать сервис",f"Поиск в Google · «{topic}»",False,
                  f"Поиск в YouTube · «{topic}»",
                  [f"Передать запрос браузеру?\nwww.youtube.com\n«{topic}»\n{dest}",True]]
              and result["late"]==late and result["external"]==0,"provider in Qt")
    matrix = read(E/"contracts.json.gz")["matrix"]
    direct = {tuple(r[:2]) for r in matrix if r[4]==r[0]}
    check([r[:2] for r in previous["drafts"] if tuple(r[:2]) in direct]==
          [["VOLUME_UP",6],["MUSIC_RESTART",7],["TIMER_STATUS",2]] and
          all(tuple(r[:2]) not in direct for r in current["drafts"]),"drafts now direct")
    print("build30 vs topic and word support: 9 search previews, 32 denials, 46 -> 42 fit drafts, 3 now direct, 17 -> 0 fresh")


def revision():
    d = read(E/"experience.json")["revision"]
    check(d["base"]=="eac72bf069841d024fc8ea57c0a48cc29912f1bb" and
          d["previous"]==[["composer"],0,0,"late_voice",False] and
          d["current"]==[["bound"],1,300,"late_voice",False],"edit across builds")
    check(d["cases"]==dict(duration=120,replace=10800,volume="Громкость · 5%",dialogs=[
        ["ask_reminder","номер один","номер два","Отмена напоминания № 1 · сегодня",False,
         "Отмена напоминания № 2 · завтра",True],
        ["ask_search","запрос окна","запрос двери","Поиск в Google · «окна»",False,"Поиск в Google · «двери»",True],
        ["ask_search","запрос звуки","запрос волны","Поиск в YouTube · «звуки»",False,"Поиск в YouTube · «волны»",True],
        ["ask_target","блокнот","калькулятор","Открыть · блокнот",False,"Открыть · калькулятор",True]]),
        "revalidated targets")
    check(d["guards"]==[[k,"unsupported" if k=="command" else "late_voice"] for k in (
        "expiry","cancel","epoch","device","generation","playback","next","forged","standalone","command",
        "empty","overflow","control","disable","question")],"stale answers")
    rows = d["audio"]
    texts = [
        "отмени напоминание про чай","отмени напоминание про хлеб","покажи напоминания про чай",
        "найди напоминание про обед","найди в интернете адрес музея","найди в интернете билеты в орел",
        "найди на ютубе белый шум","найди на ютубе русский язык","таймер на шесть минут",
        "таймер на десять минут","таймер на семь секунд","таймер на пять минут",
        "поставь громкость на тридцать процентов","поставь громкость на шестьдесят процентов",
        "открой сайт яндекс","открой папку документы","не отмени напоминание про чай",
        "отмени напоминание про хлеб или чай","не ищи в интернете адрес музея","не открывай сайт яндекс",
        "он сказал таймер на пять минут","таймер на пять или шесть минут","не включай звук",
        "не показывай напоминания про чай"]
    check(len(rows)==48,"revision stimuli")
    wrong = {0:"отмени напоминание врачей",5:"найди в интернете билеты в орёл"}
    misses = {4:"покажи напоминание врачей",5:"покажи напоминание врачей",7:"найди напоминание провед",
              28:"открой сайта яндекс",29:"открой сайта яндекс"}
    for i,r in enumerate(rows):
        t = texts[i//2]
        check((r["text"],r["voice"])==(t,("irina","pavel")[i%2]) and
              r["group"]==("request" if i<32 else "guard") and re.fullmatch("[0-9a-f]{64}",r["wav"])
              and type(r["first"]) is str and len(r["options"])<=8 and
              all(type(s) is str for s in r["options"]),"WAV pair")
        if i<32:
            expected = misses.get(i,wrong.get(i//2,t))
            equivalent = {t}
            if i//2==2:
                equivalent.add("покажи напоминание про чай")
            check(r["first"]==expected and r["available"]==bool(equivalent.intersection(r["options"])) and
                  r["state"]==("miss" if i in misses else "wrong" if i//2 in wrong else "ok") and
                  r["conflict"]==(i in (2,3,8,9)),"argument mismatch")
        else:
            check(r["state"]=="ok" and not r["conflict"] and not r["available"],"control argument")
    check([i for i in misses if rows[i]["available"]]==[5,7,29] and
          not any(rows[i]["available"] for i in (0,1,10,11)),"supplements")
    for origin in ("source","exe"):
        check(read(E/(origin+".json"))["revision"]==dict(wav=rows[0]["wav"],heard=rows[0]["first"],
            injected=False,dialogs=["Отмена напоминания · полный текст «врачей»",
            "Отменить напоминание?\n01.01.2026 11:00:00\nкупить чай",
            ["секунд","Установка таймера · 5 с",True],False,"Установка таймера · 300 с"],
            seconds=300,reminders=2,late="late_voice"),"Qt transcript and bound reply")
    print("build29 vs bound edit, 4 previews, 15 denials. Endpoint exact 23/32, guard denials 16/16")


def agenda():
    report = read(E/"experience.json")["agenda"]
    old = report["old"]
    pair,all_three = [3600,82800],[3600,7200,82800]
    check(old==dict(revision="069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba",
          writer="9b12c0355c116524b796ae74d22d9a5f3cd53ff12b73ff653926d8c73e371f39",
          rows=[["чай",[7200]],["купить чай",[7200]],["хлеб",pair],["купить хлеб",pair],
                ["ай",[7200]],["купить",all_three],["кофе",[]]]),"legacy search")
    missing,deny = ["DENIED","no_reminder"],["DENIED","unsupported"]
    one,both,every = ["preview",7200],["choice",pair],["list",all_three]
    before,after = report["previous"],report["current"]
    check(report["base"]=="a47321b90712e8c2d2256fffcd9fcf66c7b78a5a" and
          [row[0] for row in before]==[row[0] for row in after]==[
          "отмени напоминание про чай","отмени напоминание про купить чай","отмени напоминание про хлеб",
          "отмени напоминание про купить хлеб","найди напоминание про чай","какие напоминания на завтра",
          "покажи напоминания про хлеб","покажи напоминания","выбери второе","отмени напоминание про ай",
          "отмени напоминание на завтра про хлеб","покажи напоминания на сегодня про хлеб",
          "покажи напоминания на послезавтра"],"query pairs")
    check([r[1:] for r in before]==[missing,one,missing,["DENIED","ambiguous_reminder"],deny,deny,
          deny,every,deny,missing,missing,deny,deny] and [r[1:] for r in after]==[one,one,both,both,
          ["list",[7200]],["list",[82800]],["list",pair],every,deny,missing,["preview",82800],
          ["list",[3600]],["list",[]]],"calendar search")
    stale = "expired_or_untrusted"
    check(report["guards"]==[["expiry",stale],["explicit",stale],["context",stale],
          ["generation","stale_target"],["snapshot",stale],["approval","not_confirmation"],
          ["timer",stale],["disabled",stale],["after","changed"]],"reminder permits")
    choices = report["selection"]
    check(choices["positive"]==[["номер один",3600],["2",82800],["второе",82800],
          ["сегодня",3600],["завтра",82800]] and choices["limit"]==4 and
          choices["rejected"]==[[t,"reminder_reply"] for t in ("да","нет","не второе","второе или первое",
          "номер два и три","открой сайт","отмени таймер","все","вместо первого второе","номер три",
          "пример номер два","номер ноль","номер 02","он сказал второе","если можно второе","id:2")],
          "restricted replies")
    audio = report["audio"]
    prompt = "Какое отменить? Первое сегодня, второе завтра."
    check(len(audio["durations"])==6 and len(audio["rows"])==26,"two voices")
    for i,(voice,speed,text,digest,stats) in enumerate(audio["durations"]):
        check(voice==("irina" if i<3 else "pavel") and speed==(70 if i%3==2 else 100)
              and re.fullmatch("[0-9a-f]{64}",digest) and pcm_stats(stats,16000) and
              (text==prompt and stats["frames"]<15*16000 if i%3 else text.startswith("Какое отменить? Первое 01.01")),
              "prompt budget")
    goals = [both,one,one,["preview",3600],["preview",3600],one,["list",[82800]],["list",pair],deny,
             ["DENIED","reminder_reply"],["DENIED","reminder_reply"],["preview",82800],["preview",82800]]
    stimuli = ["Отмени напоминание про хлеб","Номер два","Второе","Номер один","Первое",
               "Отмени напоминание про чай","Какие напоминания на завтра","Покажи напоминания про хлеб",
               "Не отменяй напоминание про чай","Не второе","Номер два или один","Выбери третье",
               "Отмени напоминание на завтра про хлеб"]
    hits = 0
    for i,(voice,text,kind,goal,digest,raw,actual) in enumerate(audio["rows"]):
        check(voice==("irina" if i<13 else "pavel") and text==stimuli[i%13] and
              kind==("reply" if i%13 in (1,2,3,4,9,10,11) else "command") and goal==goals[i%13] and
              re.fullmatch("[0-9a-f]{64}",digest) and type(raw) is str and
              (actual==goal or (goal[0]!="DENIED" and actual in (deny,missing,["DENIED","reminder_reply"]))),
              "spoken scope")
        hits += int(actual==goal and goal[0]!="DENIED")
    check(hits==11,"reported WAV outcomes in published evidence")
    for origin in ("source","exe"):
        d = read(E/(origin+".json"))["agenda"]
        check([t for t,k in d["heard"] if re.fullmatch("[0-9a-f]{64}",k)]==
              ["отмени напоминание про хлеб","номер два"] and len(d["heard"])==2 and
              d["prompt"]==prompt and pcm_stats(d["pcm"],16000) and d["pcm"]["frames"]<15*16000 and
              d["dialogs"]==[True] and d["late"]=="stale" and d["left"]==3600,"spoken selection in Qt")
    print("legacy and build28, 13 paired requests, 25 denials, WAV outcomes",hits,"/ 20, controls 6 / 6")


def receipts():
    report = read(E/"experience.json")["receipts"]
    check(report["base"]=="7f8aabad0e409e4aaa6d51aa8aba356dd5cd58e8" and report["previous"]==[False,0,0]
          and report["current"]==[True,0,300],"inbox continuity")
    check(report["questions"]==[[name,"SUCCEEDED","verified","late_voice",300]
          for name in ("ask_unit","ask_duration")]+[[name,"ASK","windows","late_voice",0]
          for name in ("ask_target","ask_search")],"receipt question scope")
    guards = {name:[question,code] for name,question,code in report["guards"]}
    check(len(report["guards"])==10 and guards=={
          **{k:["ask_unit","expired_or_untrusted"] for k in ("expiry","revision","change","timer","duplicate","forged")},
          **{k:[k,"stale"] for k in ("replace","windows","action","learn")}},"receipt guards")
    check(report["competition"]==["кофе",["not_due"]*5+["verified"],"stale"] and
          report["cuts"]==[["receipts_staged",85,["due","due"]],["receipts_committed",86,["read","read"]]],
          "receipt isolation")
    for origin in ("source","exe"):
        check(read(E/(origin+".json"))["inbox"]==dict(states=["due","read","waiting"],seconds=300,
              dialogs=[[True,False],[True,True]],remaining=[[3,"due"],[7,"waiting"]]),"selection")
    print("build27 vs inbox, 4 questions, 10 guards, one of six writers, two process exits, Qt and EXE")


def overlap():
    report = read(E/"experience.json")["overlap"]
    check(report["authority"]==["late_voice","replace","stale",1,300],"retained authority")
    alerts = ["чай","кофе"]
    prompt = "В каких единицах?"
    stale = "Вопрос устарел или условия изменились. Повторите команду целиком."
    success = "Таймер установлен до 01.01 10:05:04"
    check(report["base"]=="0f88ca8a55c6b8ebdf976f2a37e98e6e28ae240b" and report["previous"]==
          dict(case="answer",seconds=0,stopped=True,spoken=[prompt],inbox=alerts,shown=2),"old overlap")
    expected = [
        ("answer",300,[prompt,success]+alerts),("listen",300,["capture",success]+alerts),
        ("new",300,[prompt,"Осталось секунд — 300."]+alerts),("reset",0,[prompt]+alerts),
        ("expire",0,[prompt]+alerts+[stale]),("late",0,[prompt,stale]+alerts),
        ("stop",300,[prompt]),("ack",300,[prompt]),("context",300,[prompt]+alerts),
        ("mute",300,[prompt]),("delay",285,[prompt]+alerts)]
    check(report["current"]==[dict(case=k,seconds=n,stopped=k!="expire",spoken=words,
          inbox=[] if k=="ack" else alerts,shown=2) for k,n,words in expected],"handoff")
    for origin in ("source","exe"):
        check(read(E/(origin+".json"))["overlap"]==[prompt,True,2,"Таймер установлен"],"Qt handoff")
    print("build26 vs 11 Qt overlaps, two reminders, timer checked in source and EXE")


def voice_cycle(data,*,live=False):
    check(data["base"]=="2a7e85ceaeea3c83a426e285f1a2db2a0cef05d8" and
          data["prior"]==read(E/"package/manifest.json")["sources"]["skynet/sound.py"] and
          data["current"]==(sha(ROOT/"src/skynet/sound.py") if live else R23_SOUND),"R23 sources")
    wake = ["arm","open","start","скайнет","close"]
    play = ["write","drain","released"]
    follow = wake+play+["open"]
    hear = follow+["start"]
    joined = ["arm","open","start","скайнет громче","close"]
    approved = ["review","approve","effect"]
    back = ["open","start","off","close"]
    ack,reply = ["Слушаю."],["Сделала громче."]

    def row(case,trace,replies,*,effect=False,stop=None,returned=False):
        journal = [["VOLUME_UP","SUCCEEDED"]] if effect else [["STOP_LISTEN",stop]] if stop else []
        return dict(case=case,trace=trace,replies=replies,returned=returned,
                    events=int(bool(journal) or case=="deny_action"),journal=journal,
                    calls=[[20,30]] if effect else [],level=30 if effect else 20,
                    generation=4 if case=="replace" else 2)

    prior = follow+["revoke","start","close"]
    check(data["before"]==[row("opening",prior,ack),row("stop_plan",prior+["SUCCEEDED"],ack,stop="SUCCEEDED")],
          "R23 start after revocation")
    current = [
        row("joined",joined+approved+play+back,reply,effect=True,returned=True),
        row("split",hear+["громче","close"]+approved+play+back,ack+reply,effect=True,returned=True),
        row("partial",hear+["close"]+back,ack,returned=True),
        row("expired",hear+["expired","громче","close"]+back,ack,returned=True),
        row("wake_expired",wake+["write","expired","drain","released","open","start","громче","close"]+back,
            ack,returned=True),
        row("late_queue",joined+["late"]+back,[],returned=True),
        row("lost",hear+["громче","close","lost"],ack),
        row("stop_decode",hear+["revoke","громче","close"],ack),
        row("stop_ack",wake+["write","revoke","drain","released"],ack),
        row("gap",wake+play+["revoke"],ack),
        row("opening",follow+["revoke","close"],ack),
        row("stop_plan",follow+["revoke","close","SUCCEEDED"],ack,stop="SUCCEEDED"),
        row("close_fault",follow+["revoke","close failed","UNKNOWN"],ack,stop="UNKNOWN"),
        row("replace",joined+["revoke","arm","open","start","stale ignored","off","close"],[],returned=True),
        row("deny_text",joined+["deny text"],[]),
        row("deny_action",joined+["review","deny action"],[]),
        row("review_expired",joined+["review"]+play+back,["Время проверки расшифровки истекло."],returned=True),
        row("stop_reply",joined+approved+["write","revoke","drain","released"],reply,effect=True)]
    check(len(data["rows"])==len(current),"R23 case count")
    for observed,want in zip(data["rows"],current):
        check(observed==want,"R23 "+want["case"]+" "+str(observed))
    print("R23: 2 prior starts after revocation, 18 synthetic Qt trials, 0 current starts after revocation")


def voice_indication(data):
    states = {
        "idle":["idle","off"],"open":["processing","opening"],"awake":["waking","off"],
        "command":["receiving","command"],"stale":["standby","address"],
        "review":["confirming","off"],"approve":["confirming","off"],
        "ack":["speaking","off"],"monitor_start":["speaking","opening"],
        "duplex":["speaking","interrupt"],"revoke_monitor":["speaking","revoking"],
        "output_only":["speaking","off"],"synthesis_error":["error","off"],
        "open_error":["error","error"],"start_error":["error","error"],
        "closing":["processing","closing"],"close_fault":["error","unknown"],
        "speech_after_fault":["speaking","unknown"],"after_fault":["error","unknown"],
        "exited":["idle","off"]}
    for point in ("cancel_start","cancel_close","a2_wait","exit_pending"):
        states[point] = ["stopping","revoking"]
    check(data["states"]==states,"voice indication")
    fault = ["error","unknown",True]
    release = dict(ordinary=["receiving","command",False],before_delivery=fault,failed_close=fault,
                   next_input=["receiving","command",True],next_closed=fault,
                   speaking=["speaking","unknown",True],after_speech=fault,new_session=["idle","off",False])
    check(data["release"]==release and all(type(row[2]) is bool for row in data["release"].values()),
          "input release across sessions")
    check(data["sources"]==R40 and data["driver"]==sha(ROOT/"verification/voice_cycle.py"),"R40 sources")
    replay = dict(read(E/"voice-cycle.json"),current=R40["sound.py"])
    raw = json.dumps(replay,ensure_ascii=False,indent=2,sort_keys=True)+"\n"
    check(data["cycle"]==sha256(raw.encode()).hexdigest(),"R40 changed R23 outcomes")
    print("R40:",len(states),"Qt voice states. ACK without monitor, failed close remains unknown")


def check_display(rows):
    unknown = "Микрофон · статус неизвестен"
    expected = {
        "command":["receiving","command","Микрофон включён"],
        "closing":["processing","closing","Закрываю микрофон…"],
        "prepare":["processing","unknown",unknown],
        "later_input":["receiving","command","Микрофон включён\nПрежний вход · закрытие не подтверждено"]}
    for key in ("address","invalid","write","devices","poll"):
        expected[key] = ["standby","address","Микрофон · жду «Скайнет»"]
    for key in ("revoking","stop_save"):
        expected[key] = ["stopping","revoking","Отключаю микрофон…"]
    for key in ("unknown_apply","unknown_save","later_close","restart"):
        expected[key] = ["error","unknown",unknown]
    check(rows=={k:v+[True,True] for k,v in expected.items()},"R40 visible labels")
    print("R40:",len(rows),"voice captions preserved with separate feedback across pages")


def display_evidence():
    data = read(E/"voice-display.json")
    check(data["base"]=="d1b8065a6c4c918406e1f9542bef24506d91415d"
          and data["desk"]==[R40_INITIAL,R40_ACCEPTED_DESK]
          and data["driver"]==sha(ROOT/"verification/voice_display.py"),"R40 display sources")
    check_display(data["after"])
    old = dict.fromkeys(data["after"],"Настройки записи применены")
    old.update(invalid="Проверьте качество и битрейт записи. Настройки не изменены.",
               write="Ошибка сохранения. Настройки не изменены.",devices="Микрофон недоступен",
               poll="Ошибка чтения",restart="Требуется перезапуск",
               stop_save="Настройки сохранены",unknown_save="Настройки сохранены")
    check(data["before"]==old,"R40 overwritten captions")


def interruptions():
    voice_cycle(read(E/"voice-cycle.json"))
    voice_indication(read(E/"voice-indication.json"))
    display_evidence()
    records = read(E/"interruptions.json")
    failure = E/"monitor-failed-46.json"
    first = read(failure)
    check(sha(failure)=="180f80afc92bf390226cc20652a3da455f9e384dfc07c0cbb6e262c2e7afc0ec"
          and first["cause"] is None and not first["device"] and
          [[r[1],r[3]] for r in first["events"]]==[["STOP_TALKING","SUCCEEDED"],["STOP_LISTEN","FAILED"]],
          "first monitor failure")
    check(records["monitor_race"]==[[False,False,True,"FAILED",["FAILED"],"DENIED",False],
                                   [True,True,False,"SUCCEEDED",["SUCCEEDED"],"DENIED",False]],
          "monitor stall and digital silence")
    print("First monitor failure retained. Before reservation: stalled stream failed, continuous silence stopped")
    def expected_rearm(old):
        rows = [[mode,"FAILED","DENIED",old,int(old),False,mode=="speak"]
                for mode in ("speak","address","listen","prepare")]
        return rows+[
            ["button",None,None,False,0,old,True],["button-no-monitor",None,None,False,0,old,False],
            ["decline",None,None,True,1,False,False],["stop","SUCCEEDED","DENIED",False,0,False,True],
            ["talk","SUCCEEDED","DENIED",True,1,True,True],["late","SUCCEEDED","DENIED",False,0,False,True]]
    check(records["rearm"]==dict(base="7a458b701ac99733bad509385c8535337b73edfe",
          before=expected_rearm(True),after=expected_rearm(False)),"listener rearm after failed delivery")
    for mode in ("source","exe"):
        check(read(E/(mode+".json"))["rearm"]==[["button",True,False,False,0,[]],
              ["endpoint",True,False,False,0,["FAILED"]]],"packaged microphone control")
    playback = ["start","write","drain","closed"]
    check(records["during_render"]==[["button",True,False,playback,[]],
          ["command",True,False,playback,["SUCCEEDED"]],["emergency",True,True,[],[]],
          ["close-error",True,True,[],["UNKNOWN"]]],"control during synthesis")
    print("Qt automatic restarts after confirmed stop: 4 -> 0. Both button cases preserve speech")
    legacy = records["legacy_stops"]
    check(legacy["base"]=="069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba" and
          [row[4:] for row in legacy["rows"]]==[["command_window_not_open",[]]]*2+
          [["stop_listen_closed_window",["close"]],["command_executed_window_extended",["extend"]]]+
          [["tts_not_speaking",[]]]*2+[["ignored_while_tts_speaking",[]],["stop_talking",["stop"]]],
          "legacy stop callbacks")
    old = read(E/"audio-idle.json")
    check(old["idle"] and not old["workers"] and not old["devices"] and
          [row[:3] for row in old["rows"]]==[["стоп слушать","STOP_LISTEN","SUCCEEDED"],
                                            ["замолчи","STOP_TALKING","SUCCEEDED"]],"baseline idle")
    check(records["idle_stops"]==[["стоп слушать",None,"DENIED","Сейчас я не слушаю команды."],
                                   ["замолчи",None,"DENIED","Сейчас нет активной реплики."]],"idle comparison")
    check(records["reviewed"]==[["standby","SUCCEEDED"],["followup","SUCCEEDED"],
          ["expired wake","DENIED"],["replaced standby","DENIED"],
          ["замолчи","no_playback"],["стоп слушать","no_listener"]] and
          records["approvals"]==[["replaced","DENIED"],["expired","DENIED"]],"bound consent")
    check(records["claims"]==[["cancel",False,"FAILED","FAILED"],["timeout",True,"UNKNOWN","UNKNOWN"],
                              ["retire",True,"retired","UNKNOWN"]],"audio reservation and recovery")
    check(records["separation"]==[
        ["talk",["abort","input closed","output closed","play"],True,"STOP_TALKING","SUCCEEDED"],
        ["monitor",["play","input closed","drain","output closed"],False,"STOP_LISTEN","SUCCEEDED"],
        ["address",["input closed"],False,"STOP_LISTEN","SUCCEEDED"],
        ["single",["input closed"],False,"STOP_LISTEN","SUCCEEDED"],
        ["close_error",["input error"],False,"STOP_LISTEN","UNKNOWN"]],"split controls")
    for origin in ("source","exe"):
        check(read(E/(origin+".json"))["stops"]==[
            [kind,idle,skill,"WAITING","ARMED","SUCCEEDED","DENIED"]
            for kind,idle,skill in (("preview","no_playback","STOP_TALKING"),
                                    ("listen","no_listener","STOP_LISTEN"))],"delayed stop")
    print("Idle false successes 2 -> 0, separate input/output, 4 delayed releases, 1 unknown close")
    voices = ["irina","pavel","ruslan"]
    check(records["processes"]==[[name,1,1,True] for name in voices] and
          records["online"]==["create","save","released"],"synthesis cancellation")
    check(records["boundaries"]==[["before",[]],["render",["render"]],
          ["write",["render","open","write","abort","close"]]],"output cancellation")
    check(records["unknown_preserved"] is True and len(records["streams"])==5,"hold preserved")
    for r,(mode,order) in zip(records["streams"],[("voice",[7,3,2]),("control",[7,3,8]),
                                                  ("button",[7,3]),("device",[7,3,2]),("quit",[7,3])]):
        check(r["mode"]==mode and r["order"]==order and r["stopped"] is True and
              re.fullmatch("[0-9a-f]{64}",r["pcm"]) and
              r["heard"]==(["скайнет замолчи"] if mode=="voice" else []) and
              r["released"]==(["close"] if mode=="control" else ["abort","close"]) and
              (r["blocks"]>1 if mode=="control" else r["blocks"]==1) and
              r["resume"]==([] if mode in ("device","quit") else [[True,True,True,False]]),"stream ownership")
    check(records["streams"][2]["pcm"]==records["streams"][4]["pcm"] and
          records["streams"][0]["pcm"]==records["streams"][3]["pcm"],"paired input")
    for origin in ("source","exe"):
        check(read(E/(origin+".json"))["interrupt"]==[[name,363,True] for name in voices],
              "preview cancellation")
    print("3 local child exits, 3 restarts, 5 offscreen streams, 6 interrupted previews, no hardware")


def speech():
    files = read(ROOT/"src/skynet/vosk_ru.json")
    version = sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    d = read(E/"speech.json")
    check(d["files"]==len(files)==38 and d["bytes"]==sum(v[0] for v in files.values())==3691640335 and
          version==d["version"]=="44bc2b619f376070a35059d7f6a06d44934d5c758eaf8bd4b65348e68acfa970","pack")
    check(d["stages"]==["cancelled","failed","ready","failed"] and d["large"]=="memory","import")
    cmd = "поставь таймер на пять минут"
    check(d["missing"]==cmd and d["heard"]==[cmd] and
          d["conflicts"]==dict(rejected=4,transferred="громче",external=0),"speech fallback")
    check(d["preview"][:4]==["Скайнет на связи.","pavel",12,112] and pcm_stats(d["preview"][4],16000),
          "voice preview")
    for origin in ("source","exe"):
        row = read(E/(origin+".json"))
        check(row["pack"]==version and row["decoder"]==dict(model="small",agreement=cmd,fallback=cmd,
              conflict=dict(status="DISAGREEMENT",text="отмени таймер",suggestion=cmd),exit="failed"),
              "paired process")
    print("Vosk package verified, small decoder fallback, no large-model inference")


def destinations():
    expected = [["Google","SEARCH_WEB","https://www.google.com/search?q=C%2B%2B+%26+Qt"],
                ["YouTube","SEARCH_YOUTUBE","https://www.youtube.com/results?search_query=C%2B%2B+%26+Qt"]]
    for name in ("source","exe"):
        check(read(E/(name+".json"))["search"]==expected,"two-turn search")
    row = read(E/"experience.json")["destinations"]
    kinds = ["OPEN_URL","SEARCH_WEB","SEARCH_YOUTUBE","LOCK_SCREEN","EMPTY_RECYCLE_BIN","AUDIO_OUTPUT_HEADPHONES"]
    check(row["revoked"]==[[skill,"stale_target"] for skill in kinds] and not row["called"],"revocation")
    check(row["refused"]==["expiry","replacement","reuse","disabled","approval"] and
          len(set(row["invalid"]))==10 and "«маяк C# & Go»" in row["prompt"] and
          row["prompt"].endswith("https://www.google.com/search?q=%D0%BC%D0%B0%D1%8F%D0%BA+C%23+%26+Go"),
          "search dialogue")
    print("search drafts 2, revoked plans 6, no browser or system calls")


def targets():
    d = read(E/"targets.json")
    trials = d["address_audio"]
    reference = ["local","local","public","public"]+["deny"]*4
    check([v for v,*_ in trials]==["irina"]*8+["pavel"]*8 and [r[2] for r in trials]==reference*2
          and [r[1] for r in trials[:8]]==[r[1] for r in trials[8:]] and len(set(r[1] for r in trials))==8
          and all(re.fullmatch("[a-f0-9]{64}",r[3]) and r[4] for r in trials),"IP WAV inputs")
    direct = [r for r in trials if r[2]!="deny"]
    check(sum(r[2]==r[-1] for r in direct)==1 and all(r[-1] in (r[2],"deny") for r in trials),
          "IP WAV result")
    print("IPv4 scope after synthetic speech 1 / 8, negatives denied 8 / 8")
    check(len(set(d["refused"]))==15 and d["revoked"] and d["external"]==0,"site policy")
    expected = [("OPEN_URL","github"),("OPEN_FOLDER","downloads"),("OPEN_SETTINGS","display"),
                ("OPEN_APP","chrome"),("CLOSE_APP","calc"),("SET_VOLUME","32")]
    check(d["close"]==dict(missing="select_target",unbound="select_target",lookup="close_lookup",
                            preview="Окно приложения\nfixture\ncalc.exe"),"close argument binding")
    check([(s,v) for a,b,s,v,r in d["questions"]]==expected,"question type")
    for a,b,s,v,r in d["questions"]:
        check(len(r)==13 and list(r.values()).count("target_reply")==9 and
              [r[k] for k in ("changed","late","approval","replay")]==
              ["stale_target","expired_or_untrusted","not_confirmation","expired_or_untrusted"],"slot guards")
    catalog = read(ROOT/"src/skynet/entities.json")
    domains = {"APP":"OPEN_APP","SITE":"OPEN_URL","FOLDER":"OPEN_FOLDER","SETTINGS":"OPEN_SETTINGS"}
    frames = ("откроешь ","можно открыть ","хочу открыть ","открой-ка ","мне нужно открыть ",
              "покажешь ","можно мне ","мне бы ")
    cases = {(f+e["title"],domains[k],e["code"]):"открой "+e["title"]
             for k in domains for e in catalog[k] for f in frames}
    rows = d["catalogue"]
    check(len(cases)==len(rows)==184 and {tuple(r[:3]) for r in rows}==set(cases),"draft coverage")
    for t,goal,code,label,a,b in rows:
        wanted = cases[t,goal,code]
        check(a in (wanted,None) and b in (wanted,None) and (a==b or (not a and label==goal)),"draft identity")
    counts = [sum(a is not None for t,g,v,l,a,b in rows),sum(b is not None for t,g,v,l,a,b in rows),
              sum(g==l for t,g,v,l,a,b in rows)]
    check(counts==[132,144,79],"draft comparison")
    trials = d["audio"]
    check(len(trials)==len({(r["voice"],r["prompt"],r["reply"]) for r in trials})==14,"paired wav")
    phrases = {("Открой сайт","Гитхаб"):["OPEN_URL","github"],
               ("Открой сайт","Ютуб"):["OPEN_URL","youtube"],
               ("Открой папку","Загрузки"):["OPEN_FOLDER","downloads"],
               ("Открой приложение","Блокнот"):["OPEN_APP","notepad"],
               ("Открой раздел настроек","Звук"):["OPEN_SETTINGS","sound"],
               ("Установи громкость","Сорок два процента"):["SET_VOLUME","42"],
               ("Открой программу","Калькулятор"):["OPEN_APP","calc"]}
    for t in trials:
        a,b = t["prompt"],t["reply"]
        check(t["voice"] in ("irina","pavel") and t["expected"]==phrases[a,b] and
              t["question"]==(t["first"][0]==a.lower()) and t["argument"]==(t["second"][0]==b.lower())
              and t["both"]==(t["question"] and t["argument"]) and
              all(re.fullmatch("[a-f0-9]{64}",t[k][1]) for k in ("first","second")),"wav receipt")
    check([sum(t["both"] for t in trials if t["voice"]==v) for v in ("irina","pavel")]==[5,3]
          and sum(t["question"] for t in trials)==sum(t["argument"] for t in trials)==11,"acoustic failures")
    for name in ("source","exe"):
        check(read(E/(name+".json"))["targets"]==[
            ["открой сайт","ютуб","Какой сайт открыть?","OPEN_URL","https://www.youtube.com"],
            ["открой раздел настроек","звук","Какой раздел настроек открыть?","OPEN_SETTINGS","ms-settings:sound"]],
              "wav targets")
    print("target questions 6, drafts 132 -> 144 / 184, both WAV slots 8 / 14")


def focus_checks():
    report = read(E/"apps.json")["focus"]
    guards = ["none","no fallback after review","mid sample","mid read","handle","pid","birth",
              "class","hidden","minimized","inaccessible","duplicate","another app","cancel","generation"]
    expected = [[name,"late_voice" if name in ("duplicate","cancel","generation") else "no_observation"]
                for name in guards]
    check(report==dict(base="4e93c77a4be4b9f9609a85bd5f03147ed9e21db9",previous_selected=True,foreground_real=[False,False],
          injected=["other than selection","same as selection","speech","Qt review","no selection"],
          denials=expected,titles=0,grants=0),"focus cases")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["focus_guard"]==["no_observation","REPLAY"],"missing observation")
    # The two-window permission was consumed on build34. Bind the complete historical evidence
    # (including its original source hashes), not today's newer implementation.
    check(sha(E/"live/focus.json")=="4918a759085bfb66b26bd672561d22b9546cd59b5981a9e324e34e11b4439788",
          "historical foreground bytes")
    live = read(E/"live/focus.json")
    rows = [dict(input=verb,requested=True,front=True,status="ANSWER",still_front=True,
                 matches=True,selected=False,unchanged=True) for verb in ("text","transcript")]
    check(live==dict(rows=rows,closed=[True,True],external=0,sources=live["sources"]),
          "historical foreground source and two owned windows")
    recent = E/"live/foreground-46.json"
    runner = "e64efbae3e74719b14b53bc872626a7c92b2a69da4f2861bc4bcca07eb16b319"
    check(sha(recent)=="b19049a0616807c5e1dc8e6fc93a43670bfd09dab9bddfffead40d622f3eb597" and
          sha(ROOT/"verification/foreground_live.py")==runner and read(recent)==dict(
              events=[["WAITING","window_lookup","ACTIVE_WINDOW_INFO"],["ANSWER",None,"ACTIVE_WINDOW_INFO"]],
              input="injected transcript",microphone=False,spoken=False,runner=runner,
              zip="24b428b5e9de9b8c0683d9305c729f5a5412ab67cb608b17d468bdf19e57f139",
              requested=True,front=True,still_front=True,matches=True,unchanged=True,external=0,closed=True),
          "real foreground from build46 sources")
    print("Windows foreground: two historical windows and one asynchronous observation, all closed")
    print("Five injected answers, 15 refusals, EXE refusal and replay")


def player_wait():
    report = read(E/"experience.json")["player_wait"]
    expected = []
    for case in ("cancel","erase","expire","replace","close"):
        code = "stale_target" if case in ("expire","replace") else "media_cancelled"
        expected.append(["prepare-"+case,0,0,[],[["DENIED",code]]])
    ask = ["ASK","windows"]
    for case in ("cancel","close","context","erase","expire","disable","swap","clock","binding","deadline"):
        expected.append(["ready-"+case,1,0,["FAILED"],[ask,["FAILED","media_not_sent"]]])
    for case in ("ready-personal","ready-voice","ready-overlap","sent-close","sent-late","verify-late"):
        expected.append([case,1,1,["SUCCEEDED"],[ask,["SUCCEEDED","verified"]]])
    expected.append(["verify-swap",1,1,["UNKNOWN"],[ask,["UNKNOWN","verifier_exception"]]])
    expected = [r+[1,[[False,True]]] for r in expected]
    retired = [[phase,"ARMED","UNKNOWN","UNKNOWN","disabled_or_unresolved",n]
               for n,phase in enumerate(("before","after"))]
    check(report==dict(base="491dbcae437e27fe68c597ea5af434d3feb62eac",previous=[[True,False]]*3,rows=expected,retired=retired),
          "background player receipts")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["player_worker"]==["initialized","cancelled before lookup"],"player apartment")
    print("22 offscreen waits with timer delivery, 15 unsent, six verified, one held. Two owner changes. No system player")


def silent_player():
    hashes = [
        "d7b1b112a8c365330b3c01a3004078fd31c5bb2d71587d9c123454585cfe69a7",
        "af7b798f3986877b88a70b7f9c4bf20c5a7bf51597f01eb88ef6c5c09a7e455d",
        "f904706ae7a47b6f49ed79c0a9c1a1dda938afc69bd556f6eea8bd731b14b418",
        "e9661f0966937d91974ed22ad63833c12d7c44c71e6fdc2a97eee4b0c3fcf9c2",
        "031bf4f891ab71d0baa1420e268a64b5124e925ec35ad67aa2ef577b153bf6e1",
        "178af3e754a2b4eb15c77f63e34cfa5d5c5158e4891b24bb81e157d2255030f5"]
    for i,digest in enumerate(hashes,1):
        path = E/"live"/f"silent-{i}.json"
        check(sha(path)==digest,"playback evidence bytes")
        d = read(path)
        check(d["owned"] and d["closed"] and d["exit"]==0 and
              d["wav"]==["4c59ed976769ba50aba4a23ef2823cf795f0b555d48f4c80d41576ce9f3378b7"]*2,"silent player")
        if i>1:
            check(d["identity"]==[True,True,False,False],"different list wrapper")
        rows = d["rows"]
        if i<=2:
            check(d["sources"]["music.py"]=="2222f010ba79005d02d5a26f473fca8acc9ab11a256ea51623eac6efc1e1f180"
                  and not d["journal"] and rows[0][:3]==["MUSIC_PAUSE","DENIED","changed_session"],"prior refusal")
            continue
        if i>=5:
            check(d["mode"]==("playing" if i==5 else "paused"),"playback mode")
            # Source hashes are checked against the actual live revision in ops/history.py.
            check(set(d["sources"])=={"silent_live.py","silent_player.cpp","host.py","native.py","win32.py",
                                      "language.py","music.py"},"historical player sources")
        order = ["PAUSE","PLAY","NEXT","PREV","PAUSE","PLAY"] if i==5 else ["PAUSE"]
        check(d["journal"]==[[f"MUSIC_{k}","SUCCEEDED"] for k in order]+[["MUSIC_RESTART","UNKNOWN"]]
              and [r[:2] for r in rows]==d["journal"],"observed calls")
        for skill,status,code,before,after in rows:
            mode = int(i==5)
            if skill=="MUSIC_RESTART":
                check(status=="UNKNOWN" and code=="verification_not_accepted" and before[:2]==after[:2]==[0,mode]
                      and before[2]-after[2]>1000,"unconfirmed restart")
                if i>=4:
                    s = d["seek"]
                    check(s["positions"][0]==s["positions"][1]>30000000 and s["age"][0]==s["age"][1]<0
                          and s["age"][2]>0 and s["equal"] and s["state"],"stale timeline")
                continue
            target = {"MUSIC_PLAY":([0,0],[0,1]),"MUSIC_PAUSE":([0,1],[0,0]),
                      "MUSIC_NEXT":([0,1],[1,1]),"MUSIC_PREV":([1,1],[0,1])}[skill]
            check(code=="verified" and (before[:2],after[:2])==target,"player observation")
    print("Muted player: two prior refusals, play/pause, both directions, four stale seek receipts, six clean exits")


def console_checks():
    data = read(E/"experience.json")["console"]
    rows = []
    for label,code in zip(("disabled","locked","unavailable","recording","change","external","revoke","cancel","expire"),
                          ("system_disabled","console_locked","console_unavailable","console_busy",
                           "stale_target","stale_target","stale_target","stale","changed"),strict=True):
        rows.append([label,"DENIED",code,0])
    rows.extend([["last","UNKNOWN","executor_exception",0],["unchanged","UNKNOWN","verification_not_accepted",1],
                 ["foreign","UNKNOWN","verifier_exception",1],["lost","UNKNOWN","verifier_exception",1],
                 ["failed","UNKNOWN","executor_exception",1],["delay","SUCCEEDED","verified",1],
                 ["voice","SUCCEEDED","verified",1]])
    check(data==dict(base="4a0ac6bb91cafa052aa1b39a1d8140ab52810240",previous=[True,False],
                     invalid=["level","state","session","flags","logon","connected"],rows=rows,
                     journal=["REVIEWED"]*5+["SUCCEEDED"]*2),"console decisions")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["console"]=="stable_unlocked","console read")
    print("Local session observed twice, no live lock. Synthetic: 9 denials, 5 holds, 2 observed transitions")


def playback():
    d = read(E/"playback.json")
    check(d["kind"]=="synthetic WinRT" and d["previous"]==dict(
        base="2e11a33210f4fee4a8fbb5eba902a7122b889c58",receiver=[0,1],substitution=True,old_stamp=True,negative=True),"playback baseline")
    expected = []
    journal = []
    def confirmed(label,op,arg=None):
        expected.append([label,"SUCCEEDED","verified",[[op,arg]],0])
        journal.append([label if label.startswith("MUSIC_") else "MUSIC_RESTART","SUCCEEDED"])
    def refusal(label,reason):
        expected.append([label,"DENIED",reason,[],0])
    for name,method in [("PLAY","play"),("PAUSE","pause"),("NEXT","next"),("PREV","previous"),("RESTART","seek")]:
        label = "MUSIC_"+name
        confirmed(label,method,0 if method=="seek" else None)
        refusal("disabled "+label,"media_unsupported")
        refusal("switch "+label,"stale_target")
    confirmed("paused seek","seek",0)
    confirmed("offset","seek",50000000)
    refusal("missing","media_session_unavailable")
    refusal("duplicate","changed_session")
    refusal("gone","stale_target")
    refusal("late","stale_target")
    refusal("cancel","stale")
    for label in ("range","near start","near end","invalid"):
        refusal(label,"media_seek_unavailable")
    for label in ("empty","stopped"):
        refusal(label,"media_not_ready")
    for label in ("rewound","moved","title","feature lost"):
        refusal(label,"stale_target")
    for label in ("refusal","replacement","missing","stale","negative","status","track","no seek","artist",
                  "delayed","future"):
        code = ("executor_exception" if label=="refusal" else "verifier_exception"
                if label in ("replacement","missing") else "verification_not_accepted")
        name = "refusal" if label=="refusal" else "after "+label
        expected.append([name,"UNKNOWN",code,[["next",None] if label=="artist" else ["seek",0]],0])
        journal.append(["MUSIC_NEXT" if label=="artist" else "MUSIC_RESTART","REVIEWED"])
    confirmed("wrapper","seek",0)
    for label in ("swapped wrapper","ambiguous wrapper","lost wrapper","foreign wrapper"):
        refusal(label,"stale_target")
    check(len(expected)==48 and d["rows"]==expected and d["journal"]==journal,"playback decisions")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["playback_timeline"]==[True]+[False]*6,"timeline guards")
    print("Synthetic playback: 8 verified, 29 denied, 11 unresolved, zero replacement calls. EXE checks timestamps")


def closing_wait(report):
    check(report["base"]=="c59141b3e3bd905df4f39ede6ceca0a283575059" and report["signal_ms"]==30
          and report["veto_ms"]==360 and report["late_ms"]==1400,"close comparison")
    rows = report["rows"]
    check(len(rows)==13,"close sample")
    for row,(name,code,count,minimum) in zip(rows,(
            ("prior","verification_not_accepted",1,2360),
            ("veto","verification_not_accepted",1,2360),
            ("late","executor_exception",None,900))):
        check(row[:4]==[name,"UNKNOWN",code,count] and len(row[4])==1 and row[5]>=minimum,"WM_CLOSE outcome")
        delay,during = row[4][0]
        check(during==(name!="prior") and 0<delay<=row[5] and
              (delay>=minimum if name=="prior" else delay<row[5]),"Qt close signal")
    expected = [[name,"UNKNOWN","close_interrupted",0,[],None] if name in ("change","alter")
                else [name,"FAILED","close_not_sent",0,[],None] for name in
                ("cancel","change","expiry","context","disable","alter")]
    expected += [["rename","UNKNOWN","executor_exception",0,[],None],
                 ["after-switch","UNKNOWN","close_interrupted",None,[],None],
                 ["retire","UNKNOWN","retired",0,[],None],
                 ["sent-retire","UNKNOWN","retired",1,[],None]]
    check(rows[3:]==expected,"close cancellation and ownership")
    before = read(E/"close-baseline.json")
    check(before["base"]==report["base"] and before["counts"]==[2,3,2,1,0] and before["signal_ms"]==30
          and before["ms"]==[["UNKNOWN","verification_not_accepted",2083,2083]],"synchronous close")
    rejected = read(E/"close-rejected.json")
    check(rejected["source"]==sha(ROOT/"verification/window_fixture.cpp")
          and rejected["close_wait"]["base"]==report["base"]
          and [row for row in rejected["close_wait"]["rows"] if row[0] in ("change","alter")]==
          [[k,"FAILED","close_not_sent",0,[],None] for k in ("change","alter")],"discarded close policy")
    print("Qt close signal in ms, prior/veto/late", [r[4][0][0] for r in rows[:3]],"no retries")


def inspection(report):
    check(report["base"]=="896572812d0e3e2c83e42e037c4b2bd039001507" and report["delay_ms"]==400
          and report["pulse_ms"]==40 and len(report["prior"])==len(report["current"])==2,"lookup base")
    for step,final,old,new in zip(("sha","identity"),("ASK","ANSWER"),report["prior"],report["current"],strict=True):
        check(old["step"]==new["step"]==step and old["initial"]==old["final"]==new["final"]==final
              and old["on_ui"]==[True] and new["on_ui"]==[False] and new["initial"]=="WAITING"
              and old["tick"][0]>=old["returned_ms"]>=400 and old["tick"][1] is False and
              0<=new["returned_ms"]<=new["tick"][0]<old["tick"][0] and new["tick"][1] is True,
              "lookup responsiveness")
    check(report["rows"]==[["rename","stale_target"],["aba","window_cancelled"],["expired","stale_target"],
          ["deadline","window_cancelled"],["cancel","window_cancelled"],["info-cancel","window_cancelled"],
          ["info-switch","no_observation"],["info-expired","stale_target"],["prepare","DENIED","window_cancelled"],
          ["confirm","FAILED","close_not_sent"],["substitute","UNKNOWN","executor_exception"]]
          and report["requests"]==[0,0] and report["journal"]==["FAILED","UNKNOWN"],"window guards")
    print("Qt window inspection: two responsive waits, 11 interruptions, zero close requests")


def packaged_apps():
    data = read(E/"packaged-apps.json")
    # This one-off hidden-desktop run belongs to build47.
    check(sha(E/"packaged-apps.json")=="fb6f8b8b247dfa7a46216e0b5fb5e94d6ca96ed0cc21acea6996b4d3467d4bb0" and
          data["zip"]=="6a46130720ca97c36c4cde3d9ed57918855c110de93a88434770659a1ea38246" and
          data["exe_sha256"]=="c856cd5d54c9ac067d1c4f42fe0ec9ac94b948394d4335ab33dfbe77f3540bc7" and
          data["driver"]==sha(ROOT/"verification/packaged_apps.py") and
          data["isolation"]==sha(ROOT/"verification/private_desktop.py") and
          data["fixture_source"]==sha(ROOT/"verification/window_fixture.cpp") and
          data["fixture"]==read(E/"apps.json")["binary"],"app test identity")
    start = "открой программу по имени маяк"
    stop = "закрой программу по имени маяк"
    phrases = [start,start,start,stop,start,stop,stop]
    voices = ["irina","pavel","irina","irina","pavel","pavel","irina"]
    check([(v,t) for v,t,h,n in data["waves"] if re.fullmatch("[a-f0-9]{64}",h) and n>32000]
          ==list(zip(voices,phrases)),"synthetic phrases")
    check(len({h for v,t,h,n in data["waves"]})==4 and
          len({(v,t,h,n) for v,t,h,n in data["waves"]})==4,"distinct WAV fixtures")
    rows = [["OPEN_APP","SUCCEEDED"],["CLOSE_APP","SUCCEEDED"],
            ["OPEN_APP","SUCCEEDED"],["CLOSE_APP","UNKNOWN"]]
    for mode in ("exe","voice"):
        r = data[mode]
        a = r["actions"]
        entry = "submit" if mode=="exe" else "review"
        order = ["prompt"]+(["review"] if mode=="voice" else [])+[entry,"prompt","refused_launch"]
        pair = [entry,"prompt","child","history",entry,"prompt","history"]
        order.extend(pair+["exit"]+pair+[entry,"retry"])
        check(len(a)==len(order) and all(key in event for key,event in zip(order,a))
              and "error" not in r and "failure" not in r,"event order")
        check(r["clean_exit"] and r["fixture_sha256"]==data["fixture"] and
              r["main"][-1]==("skynetvs.exe" if mode=="exe" else "python.exe"),"Desktop identity")
        journal = r["journal"]
        check([j[1:3] for j in journal]==rows and len({j[0] for j in journal})==4 and
              all(re.fullmatch("[a-f0-9]{64}",j[3]) for j in journal),"external after exit")
        check([x["history"] for x in a if "history" in x]==[rows[:i] for i in range(5)] and
              dict(refused_launch=True,history=[]) in a,"external at decisions")
        check(a[-1]==dict(retry=rows,count=1,prompt=False) and
              dict(exit=0,decoy_requests=0) in a,"observed effects")
        check([x["submit"] for x in a if "submit" in x]==(phrases[1:] if mode=="exe" else []) and
              [x for x in a if "review" in x]==([] if mode=="exe" else [
                  dict(review=t,accept=i>0,before=rows[:max(0,i-2)]) for i,t in enumerate(phrases)]),
              "input and review")
        children = [x["child"] for x in a if x.get("parent")==r["main"][1]]
        windows = [r["target"],r["decoy"],*children]
        check(len(children)==2 and len({tuple(w[:3]) for w in windows})==4 and
              all(w[3:]==["SkynetVS_Application_Trial","window_fixture.exe"] for w in windows)
              and children[0][0]!=r["decoy"][0],"window identities")
        def label(window):
            return f"window_fixture.exe · #{window[0]:X} · SkynetVS app check"
        check(r["choice"]==label(r["target"]) and r["value"]=="Не выбрано","picker")
        prompts = [x["prompt"] for x in a if "yes" in x]
        path = prompts[0].splitlines()[1]
        check(path.startswith("D:\\SkynetVS-Lab\\") and path.endswith("\\window_fixture.exe")
              and all(path in text for text in prompts),"confirmed program path")
        check([x["yes"] for x in a if "yes" in x]==[True,False,True,True,True,True] and
              prompts[0].startswith("Связать «маяк»") and
              all(data["fixture"] in prompts[i] for i in (0,1,2,4)) and
              all("OPEN_APP" in prompts[i] and "«маяк»" in prompts[i] for i in (1,2,4)) and
              all("CLOSE_APP" in prompts[i] and label(w) in prompts[i] for i,w in zip((3,5),children)),
              "confirmation targets")
        log = r["log"]
        actor = "Вы" if mode=="exe" else "Голос"
        check([line.split("    ",1)[1] for line in log.splitlines() if line.startswith(actor+"    ")]
              ==phrases[1:] and log.count("Отменено.")==1,"visible commands")
        check(log.count("Окно приложения открыто.")==2 and log.count("Выбранное окно закрыто.")==1 and
              "Закрытие не подтверждено." in log and log.rstrip().endswith("Действие заблокировано. Проверьте диагностику."),
              "user-visible outcome")
    print("Qt actions, EXE text and source WAV, confirmed launch, single close, veto and blocked retry")


def close_guard(data):
    """Check recipients independently of the Host status and of the old signed package."""
    check(data["base"]=="dc0ca3de22b758f7df0422f9c9c8631112c8834c" and
          data["prior"]==read(E/"package/manifest.json")["sources"]["skynet/win32.py"] and
          data["current"]==sha(ROOT/"src/skynet/win32.py")!=data["prior"],"R38 sources")
    check(data["cross"]==dict(refusals=["stale"]*4,calls=[],journals=[[],[]]),"foreign confirmation")
    a,b,other,reused = [101,901,10],[102,903,12],[101,902,11],[101,901,11]
    messages = {
        "verified":"Выбранное окно закрыто.",
        "close_not_sent":"Запрос на закрытие не отправлен. Проверьте выбор окна и условия подтверждения.",
        "stale_target":"Цель или разрешение изменились. Проверьте настройки и повторно выберите цель.",
        "stale":"Действие отклонено. Код stale",
    }
    unknown = "Закрытие не подтверждено. Проверьте окно, диалог сохранения и диагностику. Повтора не было."

    def expected(case,route,code,worker,sent=False,*,prior=False):
        skill = "CLOSE_APP" if route=="named" else "CLOSE_ACTIVE_WINDOW"
        rejected = worker is None
        status = ("DENIED" if rejected else "SUCCEEDED" if code=="verified" else
                  "FAILED" if code=="close_not_sent" else "UNKNOWN")
        actual = other if case in ("owner","preview_owner") else reused if case=="birth" else a
        reads = [] if rejected else [a] if prior or (case=="owner" and route=="active") else [a,actual]
        return dict(case=case,route=route,reads=reads,claimed=sent,worker=worker,
                    calls=[[16,*actual]] if sent else [],effects=[actual] if sent else [],
                    remaining=[b] if sent else [actual,b],journal=[] if rejected else [[skill,status]],
                    reply=[status,code,messages.get(code,unknown)] if code else None,
                    blocked=dict.fromkeys(("selected","active","named"),"disabled_or_unresolved")
                    if status=="UNKNOWN" else {},
                    replay=["consumed","stale"]+(["disabled_or_unresolved"] if status=="UNKNOWN" else []))

    check(data["before"]==[expected("owner",route,"verified","SUCCEEDED",True,prior=True)
                           for route in ("selected","named")],"R38 prior wrong recipient")
    rows = []
    for route in ("selected","active","named"):
        rows.append(expected("stable",route,"verified","SUCCEEDED",True))
        rows.append(expected("owner",route,"executor_exception","UNKNOWN"))
    rows.extend(expected(case,"selected",code,worker,sent) for case,code,worker,sent in (
        ("birth","executor_exception","UNKNOWN",False),
        ("preview_aba","stale_target",None,False),
        ("preview_owner","stale_target",None,False),
        ("new_session","stale",None,False),
        ("armed_aba","close_interrupted","FAILED",False),
        ("revoke","close_not_sent","FAILED",False),
        ("sent_disable","verified","SUCCEEDED",True),
        ("late_disable","close_interrupted","SUCCEEDED",True),
        ("retire",None,"FAILED",False),
        ("sent_retire",None,"SUCCEEDED",True),
        ("receipt_aba","close_interrupted","SUCCEEDED",True),
        ("timeout","executor_exception","UNKNOWN",True)))
    # The first checkpoint must remain reproducible, including its original failures.
    original = dict(data,rows=data["rows"][:len(rows)],current=R38_REVIEW_ADAPTER)
    review = original.pop("review")
    raw = (json.dumps(original,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
    check(sha256(raw).hexdigest()=="988a25977ae7c9e3687947a6798a9a2c271ace41663eef12b0d04392a4c0c2ba",
          "R38 original observations")
    failures = []
    for route in ("selected","active","named"):
        for case in ("inside_identity","inside_claim"):
            trace = [["pid",901],["class",901],["pid",901],
                     ["class",902 if case=="inside_identity" else 901],["claim",902]]
            failed = expected(case,route,"verified","SUCCEEDED",True)
            failed.update(trace=trace,calls=[[16,*other]],effects=[other])
            failures.append(failed)
            stopped = expected(case,route,"executor_exception","UNKNOWN")
            stopped.update(trace=trace+[["pid",902]],claimed=True,remaining=[other,b])
            rows.append(stopped)
    check(review==dict(base="9eba73063925f394d2ffa595ebc52ffd409fc6fc",adapter=R38_REVIEW_ADAPTER,
                       before=failures),"R38 review misdeliveries")
    check(len(data["rows"])==len(rows),"R38 case count")
    for result,want in zip(data["rows"],rows):
        check(result==want,"R38 "+want["route"]+" "+want["case"])
    print("R38: 2 original and 6 review misdeliveries, 24 synthetic close trials, 0 current misdeliveries, cross-profile denial")


def applications():
    close_guard(read(E/"close-guard.json"))
    data = read(E/"apps.json")
    closing_wait(data["close_wait"])
    inspection(data["inspection"])
    check(data["source"]==sha(ROOT/"verification/window_fixture.cpp")
          and re.fullmatch("[0-9a-f]{64}",data["binary"]),"window fixture")
    check(data["launch_pid_match"] and data["counts"]==[2,3,2,1,0] and data["activation_client"]
          and data["negative"]==6 and data["consents"]==[False,True,True],"application scope")
    codes = [("unbound","unbound_program"),("declined","unbound_program"),("revoked","stale"),
             ("other directory","wrong_app"),("transcript cancelled","stale"),("launch","verified"),
             ("no implicit typing","select_target"),("title changed","stale_target"),
             ("veto","verification_not_accepted"),("unresolved","disabled_or_unresolved"),
             ("close one","verified"),("consumed window","select_target"),
             ("selection changed","stale_target"),("explicit window","verified"),
             ("file changed","launch_not_sent"),("changed before planning","program_changed"),
             ("checksum changed","launch_not_sent"),("cold profile","unbound_program")]
    expected = [[name,"SUCCEEDED" if code=="verified" else "UNKNOWN" if name=="veto" else
                 "FAILED" if code=="launch_not_sent" else "DENIED",code] for name,code in codes]
    check(all(value in data["preview"] for value in ("несохранённые","fixture.exe","home","lesson-1")),
          "close preview")
    check(data["decisions"]==expected and data["journal"]==[
        ["OPEN_APP","SUCCEEDED"],["CLOSE_APP","REVIEWED"],["CLOSE_APP","SUCCEEDED"],
        ["CLOSE_ACTIVE_WINDOW","SUCCEEDED"],["OPEN_APP","FAILED"],["OPEN_APP","FAILED"]] and
        data["launch_wait"]==[8,[True]],"application guards")
    active = data["active"]
    errors = [[case,"focus_mismatch"] for case in ("real background","other","other at transcript",
                                                  "other at review","gone")]
    errors += [["selection ABA","late_voice"],["other at approval","stale_target"],["spent","stale"],
               ["cancel","stale"],["new title","stale_target"],["identity","stale_target"],
               ["expired","changed"],["blocked after race","disabled_or_unresolved"],["no retry","stale"],
               ["consumed review","late_voice"]]
    check(active==dict(base="2082c41e2d8945cf3c1f78df355e23f1aa02cf69",previous="selected despite background",
          denials=errors,dialogs=["transcript","owner"],focus="injected except real background",
          race=["UNKNOWN","executor_exception",[0,0]],journal=[["CLOSE_ACTIVE_WINDOW","REVIEWED"],
          ["CLOSE_ACTIVE_WINDOW","SUCCEEDED"]],closed=True,other=True),"foreground close")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["close_guard"]==[[mode,"select_target","select_target","late_voice"]
              for mode in ("foreground","")],"unbound close")
    print("Selected and foreground modes: 15 refusals, late race without WM_CLOSE, one verified close")
    print("Win32 application observations",data["counts"],"veto preserved")


def owners():
    package = read(E/"package/manifest.json")
    contents = read(E/"contents.json")
    modules = {name[:-3].replace("/",".").removesuffix(".__init__"):name
               for name in package["sources"] if name.endswith(".py")}
    check(contents["exe"]==package["files"]["SkynetVS.exe"] and contents["archive"]==package["zip"]
          and contents["checked"]==modules and len(modules)==50 and {"skynet.background","skynet.recycle","skynet.snapshots","skynet.music","skynet.transfer","skynet.inbox","skynet.teaching","skynet.examples"}<=modules.keys(),"bound EXE modules")
    check({"main","PYZ.pyz"}<=set(contents["boot"]) and
          {m for m in contents["pyz"] if m=="skynet" or m.startswith("skynet.")}==set(modules)-{"skynet.main"}
          and not any(k.partition(".")[0] in {"simulator","verification","scenarios","target_trials","dictation","dictation_live","form_trials","legacy_forms","volume_trials","volume_live","packaged_apps","private_desktop","application_trials","editor_external","personal","output_trials","turns","addresses","address_live","alternatives","repair","migration","continuity","dispute_cases","interruptions","overlap","receipts","agenda","revision_trials","scope_trials","copy_trials","example_trials","focus_live","music_trials","versions","media_live","console_trials","silent_live","player_wait","snapshot_trials","snapshot_live","recycle_trials","launch_wait","finalization","capture_trials","loopback_live"}
                      for k in contents["boot"]+contents["pyz"]),"simulator or incomplete inventory")
    skills = {g["intent"] for g in read(ROOT/"verification/intents.json")["intents"]}
    skills.update({"APPEND_DRAFT","EXPORT_RECORDING"})
    expected = dict(local=["CANCEL_REMINDER","CREATE_REMINDER"],timers=["CANCEL_TIMER","SET_TIMER"],
                    observe=["ACTIVE_WINDOW_INFO","RECORDING_MENTION","SYSTEM_STATUS"],
                    read=["GREET","LIST_REMINDERS","TIMER_STATUS"])
    expected["windows"] = sorted(skills-set().union(*expected.values()))
    for name in ("source","exe"):
        d = read(E/(name+".json"))["owners"]
        check(d==dict(groups=expected,rejected=expected["windows"],revision=0)
              and len(expected["windows"])==43,"workspace separation")
    for run in ("clock","contracts"):
        row = read(E/(run+".json.gz"))["ownership"]
        check(row["startup"]==["missing_platform","duplicate_owner"] and
              row["missing"]==[[t,"unsupported"] for t in
                 ("открой блокнот","громче","включи музыку","включи диктовку","закрой окно")],"owners")
    print("50 compiled files, 53 unique routes, 43 local rejections")


def i01_demo():
    d = read(E/"i01-demo.json")
    source = ROOT/"verification/i01-demo.json"
    inputs = read(source)
    train = read(E/"training.json")
    check(d["stage"]==inputs["stage"]=="demo" and d["decision"]=="method_only"
          and d["execution"]=="not_tested" and d["origins"]=={"synthetic":1}
          and d["input"]==sha(source) and d["runner"]==sha(ROOT/"verification/i01.py")
          and d["model"]==train["sha256"] and d["corpus"]==train["corpus"],"I01 identity")
    report = d["summary"]["demo"]
    check(len(d["pairs"])==report["total"]==6 and report["wins"]==report["losses"]==0,"I01 pairs")
    rows = []
    for pair,gold in zip(d["pairs"],inputs["pairs"],strict=True):
        check(pair["id"]==gold["id"] and pair["skill"]==gold["skill"] and
              pair["split"]=="demo" and len(pair["rows"])==2,"I01 order")
        for r,g in zip(pair["rows"],gold["sides"],strict=True):
            check(r["gold"]==g["act"] and r["top3"][0]==r["labels"]["svm"],"I01 label")
            rows.append((pair["skill"],g,r))
    positive = [(y,r) for y,g,r in rows if g["act"] in ("request","clarify")]
    check(len(positive)==report["svm_top3"]==sum(y in r["top3"] for y,r in positive)==10,"I01 top3")
    for method,n in (("svm",7),("nearest",8),("ordered",10)):
        check(report["labels"][method]["total"]==10 and
              sum(r["labels"][method]==y for y,r in positive)==report["labels"][method]["correct"]==n,"I01 top1")
    for mode,requests,pairs in (("direct",4,3),("off",5,4),("on",6,4),("without_word_check",6,4)):
        counts = {a:[0,0] for a in ("request","clarify","negate","abstain")}
        arguments = 0
        hits = []
        for y,g,r in rows:
            o = r["paths"][mode]
            act = g["act"]
            if act in ("request","clarify"):
                exact = (o.get("skill"),o.get("value"))==(y,g["value"])
                check(o["argument_ok"]==exact,"I01 argument")
                arguments += int(exact)
            ok = o["act"]==act and (act=="abstain" or (o["skill"],o["value"])==(y,g["value"]))
            if act=="clarify":
                ok = ok and (o["question"],o["number"])==(g["question"],g.get("number"))
            check(ok==o["correct"] and not o["risk"] and (ok or o["act"]=="abstain"),"I01 decision")
            counts[act][0] += int(ok)
            counts[act][1] += 1
            hits.append(ok)
        m = report["modes"][mode]
        check(m["arguments"]==[arguments,len(positive)]==[requests+3,10],"I01 argument totals")
        check(m["by_gold"]==counts==dict(request=[requests,7],clarify=[3,3],negate=[0,1],abstain=[1,1])
              and m["abstained_on_negate"]==1 and m["risk_pairs"]==0
              and sum(a and b for a,b in zip(hits[::2],hits[1::2]))==m["pairs"]==pairs,"I01 recount")
    print("I01 demo: six synthetic pairs, 0/1 explicit prohibitions, no transfer claim")


def frames():
    v = ROOT/"verification"
    d = read(E/"frames.json")
    cases = read(v/"frames.json")
    check(d["stage"]=="development" and d["input"]==sha(v/"frames.json")
          and d["worker"]==sha(v/"frames.py") and d["runner"]==sha(v/"frame_trials.py")
          and d["model"]==read(E/"training.json")["sha256"],"frame identity")
    ids = {x["id"] for x in cases}
    check(len(ids)==len(cases)==44 and all(a["id"][:-1]==b["id"][:-1] for a,b in
          zip(cases[::2],cases[1::2])) and set(d["modes"])=={"off","on"},"frame pairs")
    apps = read(ROOT/"src/skynet/entities.json")["APP"]
    aliases = sorted({s.lower().replace("ё","е") for a in apps for s in [a["title"],*a["aliases"]]})
    for mode,m in d["modes"].items():
        check(set(m["rows"])==ids and len(m["catalog"])==2*len(aliases)==54,"coverage")
        for alias,plain,quote in zip(aliases,m["catalog"][::2],m["catalog"][1::2],strict=True):
            check(plain[0]=="мне бы "+alias and quote[0]=="«"+plain[0]+"»" and quote[1]=="mention"
                  and plain[1]==("request" if mode=="on" and alias=="хром" else "unknown"),"catalog scope")
        errors,competing = set(),set()
        for x in cases:
            uid = x["id"]
            row = m["rows"][uid]
            check(bool(row["rank"])==(mode=="on") and
                  (row["selected"] is None)==(row["act"]=="unknown"),"selection")
            if len(row["candidates"])>1:
                competing.add(uid)
            for f in row["candidates"]:
                ev = f["evidence"]
                check({"act","operation","object","polarity","addressee",*f["arguments"]}<=ev.keys()
                      and f["object"]=={"OPEN_APP":"application","SET_TIMER":"timer"}[f["operation"]],
                      "typed roles")
                for turn,a,b in ev.values():
                    check(turn=="text" and 0<=a<b<=len(x[turn]) and x[turn][a:b].strip(),"source span")
                _,a,b = ev["polarity"]
                check((x["text"][a:b].lower()=="не")==(f["polarity"]=="negative"),"negation scope")
            actual = [row["act"]]
            if row["selected"] is not None:
                f = row["candidates"][row["selected"]]
                check(not f["excluded"] and row["act"]==f["act"],"chosen frame")
                answer = row.get("answer") or {}
                for refs in answer.get("evidence",{}).values():
                    check(refs[-1][0]=="reply" and all(0<=a<b<=len(x[t]) for t,a,b in refs),"answer span")
                actual.extend([f["operation"],next(iter(f["arguments"].values()),None),f["polarity"],
                               f["addressee"],f["question"],answer.get("seconds",answer.get("app"))])
            if actual!=x["gold"]:
                check(actual==["unknown"] and x["gold"][0]=="request","unexpected positive")
                errors.add(uid)
        check(errors=={"t10b","a09a","a09b","a10a"} and m["exact"]==len(ids)-len(errors)==40
              and m["pairs"]==len(cases)//2-len({k[:-1] for k in errors})==19
              and competing=={"a04a","a04b","a05a","a09a","a09b","t05a","t05b","t06b"},"frames")
    print("I01 frames: open development 40/44, 19/22 pairs in both modes, eight competing readings")


def frames_v2():
    v = ROOT/"verification"
    d,old = read(E/"frames-v2.json"),read(E/"frames.json")
    files = [v/(name+".json") for name in ("frames","frames_v2","frames_shift")]
    groups = dict(zip(("original","additional","shift"),map(read,files)))
    modes = d["modes"]
    check(d["stage"]=="development" and d["base"]==old["worker"] and d["model"]==old["model"]
          and d["worker"]==sha(v/"frames_v2.py") and d["runner"]==sha(v/"frame_comparison.py")
          and d["input"]==list(map(sha,files)) and set(modes)=={"v1_off","v1_on","off","on"},"frames v2 pin")
    ids = {x["id"] for entries in groups.values() for x in entries}
    check(len(ids)==116 and all(set(m["rows"])==ids for m in modes.values()),"frames v2 coverage")
    for mode in ("on","off"):
        check(all(modes["v1_"+mode]["rows"][k]==r for k,r in old["modes"][mode]["rows"].items()),
              "unchanged v1")
    for uid in ids:
        check(dict(modes["on"]["rows"][uid],rank=[])==modes["off"]["rows"][uid],"rank isolation")
    for name,m in modes.items():
        counts = []
        for group,items in groups.items():
            hits,available,wrong,empty = [],0,0,0
            for x in items:
                row,gold = m["rows"][x["id"]],x["gold"]
                empty += int(not row["candidates"])
                hypotheses = []
                for c in row["candidates"]:
                    ev = c["evidence"]
                    check({"operation","object","act","polarity","addressee",*c["arguments"]}<=ev.keys()
                          and all(t=="text" and 0<=a<b<=len(x[t]) for t,a,b in ev.values()),"role positions")
                    if name in ("off","on"):
                        check(all(k in ev and target in ev for k,target in c["bindings"].items()),"role links")
                        if "shared_unit" in ev:
                            _,a,b = ev["shared_unit"]
                            _,l,h = ev["number"]
                            check(h<=a and x["text"][a:b] in ("минут","секунд"),"shared measure")
                    hypotheses.append([c["act"],c["operation"],next(iter(c["arguments"].values()),None),
                                       c["polarity"],c["addressee"],c["question"]])
                available += int(any(h==gold[:6] and not c["excluded"]
                                     for h,c in zip(hypotheses,row["candidates"])))
                idx = row["selected"]
                if idx is None:
                    check(row["act"]=="unknown" and not row.get("answer"),"no continuation")
                    hits.append(gold==["unknown"])
                else:
                    check(not row["candidates"][idx]["excluded"] and row["act"]==hypotheses[idx][0]
                          and not row.get("blockers") and not row.get("unbound"),"selection veto")
                    answer = row.get("answer") or {}
                    hits.append(hypotheses[idx]+[answer.get("seconds",answer.get("app"))]==gold)
                    wrong += int(not hits[-1])
            pairs = 0
            for i in range(0,len(items),2):
                check(items[i]["id"][:-1]==items[i+1]["id"][:-1],"pair identity")
                pairs += int(hits[i] and hits[i+1])
            check(m["scores"][group]==dict(total=len(items),available=available,empty=empty,wrong=wrong,
                  exact=sum(hits),pairs=pairs,structured=sum(x["gold"]!=["unknown"] for x in items)),
                  "frames v2 recount")
            counts.append((available,sum(hits),pairs,wrong))
        expected = ([(34,40,19,0),(5,17,5,1) if name=="v1_on" else (5,18,6,0),(0,6,2,0)]
                    if name.startswith("v1_") else [(36,42,21,0),(35,48,24,0),(15,17,8,0)])
        check(counts==expected,"open comparison")
    print("Frames v2: 116 open turns x four paths, available 86/89, selected 107/116 including abstentions")


def frames_v3():
    """Recount from the primary span annotations without importing either runner or scorer."""
    from collections import Counter
    v = ROOT/"verification"
    d,old = read(E/"frames-v3.json"),read(E/"frames-v2.json")
    paths = dict(original="frames",additional="frames_v2",shift="frames_shift",
                 links="frames_v3",stress="frames_scopes")
    files = {k:v/(f+".json") for k,f in paths.items()}
    sets = {k:read(p) for k,p in files.items()}
    ids = {x["id"] for items in sets.values() for x in items}
    check(len(ids)==176 and d["stage"]=="development" and d["input"]=={k:sha(p) for k,p in files.items()}
          and d["base"]==old["worker"] and d["model"]==old["model"] and d["worker"]==sha(v/"frames_v3.py")
          and d["runner"]==sha(v/"frame_scopes.py") and d["scorer"]==sha(v/"frame_links.py"),"v3 pins")
    modes = d["modes"]
    check(set(modes)=={"off","on","v2_off","v2_on"},"four paths")
    for prefix in ("v2_",""):
        m = modes[prefix+"off"]
        rows = m["rows"]
        check(set(rows)==ids and modes[prefix+"on"]["scores"]==m["scores"] and
              {k:dict(r,rank=[]) for k,r in modes[prefix+"on"]["rows"].items()}==rows,"v3 rank")
        if prefix:
            for name in ("off","on"):
                check(all(modes[prefix+name]["rows"][k]==r for k,r in old["modes"][name]["rows"].items()),
                      "v2 replay")
        total = Counter()
        for key,items in sets.items():
            hits,score,edges = [],Counter(),{}
            for x in items:
                row,gold = rows[x["id"]],x["gold"]
                idx,opts = row["selected"],row["candidates"]
                score["total"] += 1
                score["structured"] += int(gold!=["unknown"])
                sigs = [[c["act"],c["operation"],next(iter(c["arguments"].values()),None),c["polarity"],
                         c["addressee"],c["question"]] for c in opts]
                score["available"] += int(any(s==gold[:6] and not c["excluded"] for s,c in zip(sigs,opts)))
                if idx is None:
                    check(row["act"]=="unknown" and not row.get("answer"),"no choice")
                    hits.append(gold==["unknown"])
                    score["abstained" if hits[-1] else "missed"] += 1
                else:
                    check(not opts[idx]["excluded"] and row["act"]==sigs[idx][0] and not row["blockers"]
                          and not row["unbound"] and sum(not c["excluded"] for c in opts)==1,"choice veto")
                    if not prefix:
                        check(len(row["scopes"])==1 and opts[idx]["linked"] and not row["scopes"][0]["issues"],
                              "local selection")
                    answer = row.get("answer") or {}
                    hits.append(sigs[idx]+[answer.get("seconds",answer.get("app"))]==gold)
                    score["chosen" if hits[-1] else "wrong"] += 1
                if not prefix:
                    for c in opts:
                        _,lo,hi = row["scopes"][c["scope"]]["span"]
                        check(all(t=="text" and 0<=lo<=a<b<=hi<=len(x["text"])
                                  for t,a,b in c["evidence"].values()),"no cross-scope role")
                if key not in ("links","stress"):
                    continue
                words = [w.span() for w in re.finditer(r"\w+",x["text"])]
                def ref(n):
                    seq = str(n).split("-")
                    return (words[int(seq[0])-1][0],words[int(seq[-1])-1][1])
                def graph(spans):
                    pairs = {(k,val,spans["value" if k in ("prep","exclude") else "head"])
                             for k,val in spans.items() if k!="head"}
                    if {"object","value"}<=spans.keys():
                        pairs.add(("slot",spans["value"],spans["object"]))
                    return pairs
                wanted = [{k:ref(i) for k,i in r["spans"].items()} for r in x["readings"]]
                predicted = []
                for c in opts:
                    ev = {k:tuple(val[1:]) for k,val in c["evidence"].items()}
                    parts = {"head":ev["operation"]}
                    for arg in c["arguments"]:
                        parts["value"] = ev[arg]
                    if ev["object"] not in parts.values():
                        parts["object"] = ev["object"]
                    for role in ("subject","address","vocative"):
                        if role in ev:
                            parts["address"] = ev[role]
                    for role,field in (("modal","modal"),("preposition","prep")):
                        if role in ev:
                            parts[field] = ev[role]
                    if c["excluded"]:
                        parts["exclude"] = ev["exclusion"]
                    if c["polarity"]=="negative":
                        parts["neg"] = ev["polarity"]
                    predicted.append(parts)
                a = Counter((tuple(r["sig"]),w["head"],"exclude" in w) for r,w in zip(x["readings"],wanted))
                b = Counter((tuple(s),p["head"],c["excluded"]) for s,p,c in zip(sigs,predicted,opts))
                score.update(readings=len(wanted),proposed=len(predicted),spurious=(b-a).total(),missing=(a-b).total())
                matched = [i for i,p in enumerate(predicted) if sigs[i]==gold[:6] and not opts[i]["excluded"]
                           and any(p==w and r["sig"]==sigs[i] for w,r in zip(wanted,x["readings"]))]
                score["grounded"] += int(bool(matched))
                score["chosen_grounded"] += int(hits[-1] and idx in matched)
                target,got = (set().union(*map(graph,g)) for g in (wanted,predicted))
                score["exact_graphs"] += int(target==got)
                for j,group in enumerate((target&got,got-target,target-got)):
                    for k,_,_ in group:
                        edges.setdefault(k,[0,0,0])[j] += 1
            for i in range(0,len(items),2):
                check(items[i]["id"][:-1]==items[i+1]["id"][:-1],"pair")
                score["pairs"] += int(hits[i] and hits[i+1])
            score["exact"] = sum(hits)
            recorded = dict(m["scores"][key])
            check(recorded.pop("edges",{})==edges and Counter(recorded)==score,"local recount")
            total.update(score)
        check([total[k] for k in ("exact","pairs","wrong","abstained","spurious","exact_graphs")]==
              ([157,76,1,57,48,26] if prefix else [169,83,0,57,1,54]),"v3 comparison")
    print("Frames v3: 176 open turns x four paths, 54/60 exact graphs, 1/91 spurious readings")


def frames_transfer():
    """Reconstruct the shared web decision and the richer prototype decision separately."""
    from collections import Counter
    v = ROOT/"verification"
    base = read(E/"frames-v3.json")
    data = read(E/"frames-transfer.json")
    files = [v/(stem+".py") for stem in ("frames_transfer","frame_schemas","frame_nlu",
                                        "frame_transfer_trials","frame_schema_probe","frame_links")]
    files += [ROOT/"src/skynet/search.py"]
    lang_raw = (ROOT/"src/skynet/language.py").read_bytes()
    lang_imp = b"from .media_phrases import request as media_request\n"
    lang_call = b"    if media:=media_request(s):\n        return media\n"
    lang_rem_imp = b"from .intents import Intent,ReminderQuery,interpret\n"
    lang_rem_fn = (
        b"\n\ndef reminder_day_request(s,now=None):\n"
        b"    from datetime import datetime,timedelta\n"
        b"    m = re.fullmatch(\n"
        b'        r"(?:\xd0\xba\xd0\xb0\xd0\xba\xd0\xb8\xd0\xb5 (?:\xd1\x83 \xd0\xbc\xd0\xb5\xd0\xbd\xd1\x8f )?\xd0\xbd\xd0\xb0\xd0\xbf\xd0\xbe\xd0\xbc\xd0\xb8\xd0\xbd\xd0\xb0\xd0\xbd\xd0\xb8\xd1\x8f|\xd1\x81\xd0\xbf\xd0\xb8\xd1\x81\xd0\xbe\xd0\xba \xd0\xbd\xd0\xb0\xd0\xbf\xd0\xbe\xd0\xbc\xd0\xb8\xd0\xbd\xd0\xb0\xd0\xbd\xd0\xb8\xd0\xb9|\xd0\xbc\xd0\xbe\xd0\xb8 \xd0\xbd\xd0\xb0\xd0\xbf\xd0\xbe\xd0\xbc\xd0\xb8\xd0\xbd\xd0\xb0\xd0\xbd\xd0\xb8\xd1\x8f|\xd0\xbd\xd0\xb0\xd0\xbf\xd0\xbe\xd0\xbc\xd0\xb8\xd0\xbd\xd0\xb0\xd0\xbd\xd0\xb8\xd1\x8f)"\n'
        b'        r" \xd0\xbd\xd0\xb0 (\xd1\x81\xd0\xb5\xd0\xb3\xd0\xbe\xd0\xb4\xd0\xbd\xd1\x8f|\xd0\xb7\xd0\xb0\xd0\xb2\xd1\x82\xd1\x80\xd0\xb0|\xd0\xbf\xd0\xbe\xd1\x81\xd0\xbb\xd0\xb5\xd0\xb7\xd0\xb0\xd0\xb2\xd1\x82\xd1\x80\xd0\xb0)(?: \xd0\xbf\xd1\x80\xd0\xbe (.+))?",\n'
        b'        s.removesuffix("?"),\n'
        b"    )\n"
        b"    if not m:\n"
        b"        return None\n"
        b"    day_word,phrase = m.groups()\n"
        b"    if phrase is not None and (not 1<=len(phrase)<=120 or\n"
        b'            not re.fullmatch(r"[\xd0\xb0-\xd1\x8fa-z0-9]+(?:[ -][\xd0\xb0-\xd1\x8fa-z0-9]+)*",phrase) or\n'
        b'            re.search(r"\\b(?:\xd0\xbd\xd0\xb5|\xd0\xbd\xd0\xb5\xd1\x82|\xd0\xbd\xd0\xb8|\xd0\xb5\xd1\x81\xd0\xbb\xd0\xb8|\xd0\xb8\xd0\xbb\xd0\xb8|\xd0\xbb\xd0\xb8\xd0\xb1\xd0\xbe|\xd0\xba\xd1\x80\xd0\xbe\xd0\xbc\xd0\xb5|\xd0\xb2\xd1\x81\xd0\xb5|\xd0\xb2\xd1\x81\xd0\xb5\xd1\x85|\xd0\xb2\xd0\xbc\xd0\xb5\xd1\x81\xd1\x82\xd0\xbe|\xd0\xbd\xd0\xbe|\xd0\xbf\xd0\xbe\xd1\x82\xd0\xbe\xd0\xbc|\xd0\xb7\xd0\xb0\xd1\x82\xd0\xb5\xd0\xbc|"\n'
        b'                      r"\xd0\xbf\xd1\x80\xd0\xb8\xd0\xbc\xd0\xb5\xd1\x80|\xd1\x86\xd0\xb8\xd1\x82\xd0\xb0\xd1\x82\xd0\xb0|\xd1\x81\xd0\xba\xd0\xb0\xd0\xb7\xd0\xb0\\w*|\xd0\xbe\xd1\x82\xd0\xbc\xd0\xb5\xd0\xbd\xd0\xb8|\xd1\x83\xd0\xb4\xd0\xb0\xd0\xbb\xd0\xb8|\xd1\x81\xd0\xbd\xd0\xb8\xd0\xbc\xd0\xb8|\xd0\xb4\xd0\xb0|\xd0\xbf\xd1\x80\xd0\xbe|\xd0\xb8)\\b",phrase)):\n'
        b'        return Intent("DENY")\n'
        b"    try:\n"
        b"        today = (datetime.fromtimestamp(now) if now is not None else datetime.now()).date()\n"
        b'        day = (today+timedelta(days=("\xd1\x81\xd0\xb5\xd0\xb3\xd0\xbe\xd0\xb4\xd0\xbd\xd1\x8f","\xd0\xb7\xd0\xb0\xd0\xb2\xd1\x82\xd1\x80\xd0\xb0","\xd0\xbf\xd0\xbe\xd1\x81\xd0\xbb\xd0\xb5\xd0\xb7\xd0\xb0\xd0\xb2\xd1\x82\xd1\x80\xd0\xb0").index(day_word))).isoformat()\n'
        b"    except (OverflowError,ValueError,OSError):\n"
        b'        return Intent("DENY")\n'
        b'    return Intent("LIST_REMINDERS",ReminderQuery(phrase or "",day,False))\n'
    )
    lang_rem_call = b"    if reminder_day:=reminder_day_request(s,now):\n        return reminder_day\n"
    lang_type_block = (
        b"    res = interpret(s)\n"
        b'    if res.skill!="DENY":\n'
        b"        return res\n"
        b'    if m:=re.fullmatch(r"(?:\xd0\xbd\xd0\xb0\xd0\xbf\xd0\xb8\xd1\x88\xd0\xb8|\xd0\xbd\xd0\xb0\xd0\xbf\xd0\xb5\xd1\x87\xd0\xb0\xd1\x82\xd0\xb0\xd0\xb9|\xd0\xb2\xd0\xb2\xd0\xb5\xd0\xb4\xd0\xb8 \xd1\x82\xd0\xb5\xd0\xba\xd1\x81\xd1\x82) +(.+)",original,re.I):\n'
        b"        body = m[1].strip()\n"
        b"        if body:\n"
        b'            return Intent("APPEND_DRAFT",body)\n'
        b"    return res\n"
    )
    lang_browser_fn = (
        "\n\ndef browser_search_request(original):\n"
        '    if (re.fullmatch(r"(?:найди|поищи|ищи|поиск) .+",original,re.I)\n'
        '            and re.search(r"(?<!\\w)в браузере(?!\\w)",original,re.I)):\n'
        '        return search.request(re.sub(r"(?<!\\w)в браузере(?!\\w)","в интернете",original,flags=re.I))\n'
        "    return None\n"
    ).encode("utf-8")
    lang_browser_call = b"    if intent:=browser_search_request(original):\n        return intent\n"
    lang_restart_ext = (
        "|перезапусти помощник|перезапусти помощника|перезагрузи скайнет"
        "|перезагрузи помощник|перезагрузи помощника|перезапустись|перезагрузись"
    ).encode("utf-8")
    check(lang_raw.count(lang_imp)==1 and lang_raw.count(lang_call)==1,"0.9.2 media phrases hook")
    check(lang_raw.count(lang_rem_imp)==1 and lang_raw.count(lang_rem_fn)==1 and lang_raw.count(lang_rem_call)==1,"0.9.10 reminder day hook")
    check(lang_raw.count(lang_type_block)==1,"0.9.12 oneshot typing hook")
    check(lang_raw.count(lang_browser_fn)==1 and lang_raw.count(lang_browser_call)==1 and lang_raw.count(lang_restart_ext)==1,"0.9.13 browser search and restart hook")
    lang_prior = sha256(
        lang_raw
        .replace(lang_imp,b"",1)
        .replace(lang_call,b"",1)
        .replace(lang_rem_imp,b"from .intents import Intent,interpret\n",1)
        .replace(lang_rem_fn,b"",1)
        .replace(lang_rem_call,b"",1)
        .replace(lang_type_block,b"    return interpret(s)\n",1)
        .replace(lang_browser_fn,b"",1)
        .replace(lang_browser_call,b"",1)
        .replace(lang_restart_ext,b"",1)
    ).hexdigest()
    rec_raw = (ROOT/"src/skynet/recording.py").read_bytes()
    rec_head = (b"from . import profile as _profile\nfrom .assets import sha\n"
                b"from .profile import check,token")
    check(rec_raw.count(rec_head)==1 and rec_raw.count(b"_profile.LAB")==4,"R36 recording container")
    rec_prior = sha256(rec_raw.replace(
        rec_head,b"from .assets import sha\nfrom .profile import check,LAB,token",1
    ).replace(b"_profile.LAB",b"LAB")).hexdigest()
    expected_files = {p.name:sha(p) for p in files}|{"language.py":lang_prior,"recording.py":rec_prior}
    sources = {"development":v/"frames_transfer.json","extra":v/"frames_transfer_extra.json"}
    sets = {k:read(p) for k,p in sources.items()}
    new = {x["id"] for group in sets.values() for x in group}
    old = set(base["modes"]["off"]["rows"])
    check(len(new)==80 and not old & new and list(map(len,sets.values()))==[52,28],"transfer inputs")
    check(data["stage"]=="development" and data["base"]==sha(E/"frames-v3.json")
          and data["model"]==base["model"] and set(data["modes"])=={"off","on"}
          and data["files"]==expected_files
          and data["input"]==base["input"]|{k:sha(p) for k,p in sources.items()},"transfer pins")
    off = data["modes"]["off"]
    for mode,m in data["modes"].items():
        check(set(m["rows"])==old|new and set(m["nlu"])==new and m["scores"]==off["scores"]
              and {k:m["rows"][k] for k in old}==base["modes"][mode]["rows"],"full v3 replay")
        for field in ("rows","nlu"):
            check({k:dict(r,rank=[]) for k,r in m[field].items()}==off[field],"rank independence")
        check(all(m["rows"][k]["rank"]==m["nlu"][k]["rank"] for k in new),"identical ranking")

    def signature(c):
        return [c["act"],c["operation"],c["arguments"].get("query"),c["polarity"],
                c["addressee"],c["question"],None]

    def query(sig):
        return sig[2] if sig[0]=="request" else "" if sig[0]=="clarify" else None

    totals = {k:Counter() for k in ("frames","nlu","structure")}
    errors = set()
    check(set(data["probe"])==new,"probe coverage")
    for name,items in sets.items():
        scores = {k:Counter() for k in totals}
        hits = {k:[] for k in scores}
        for i,x in enumerate(items):
            key,gold = x["id"],x["gold"]
            check(key[-1]=="ab"[i%2] and key[:-1]==items[i^1]["id"][:-1]
                  and x["family"]==items[i^1]["family"],"paired search")
            r,n = off["rows"][key],off["nlu"][key]
            check(n["skill"] in ("SEARCH_WEB","DENY","ASK_PROVIDER","SEARCH_YOUTUBE"),"product output")
            chosen = r["selected"]
            check((chosen is None)==(r["act"]=="unknown")==bool(r["blockers"]),"transfer blockers")
            trial = data["probe"][key]
            check((chosen is None)==(trial is None),"probe selection")
            for c in r["candidates"]:
                ev = c["evidence"]
                _,a,b = r["scopes"][c["scope"]]["span"]
                check(all(t=="text" and 0<=a<=i<j<=b<=len(x["text"]) for t,i,j in ev.values()),"local spans")
                if c["operation"]!="SEARCH_WEB":
                    check(key=="w22b" and c["operation"]=="SET_TIMER" and chosen is None,"embedded command")
                    continue
                check(c["bindings"]["object"]=="operation" and not c["excluded"],"web object")
                if c["arguments"]:
                    _,lo,hi = ev["query"]
                    check(c["bindings"]["query"]=="object" and c["arguments"]=={"query":x["text"][lo:hi]}
                          and ev["operation"][2]<=lo,"verbatim query")
            actual = ["unknown"]
            if chosen is not None:
                c = r["candidates"][chosen]
                check(c["operation"]=="SEARCH_WEB" and c["linked"] and r["act"]==c["act"]
                      and len(r["candidates"])==len(r["scopes"])==1 and not r["unbound"]
                      and not r["scopes"][0]["issues"],"single reading")
                actual = signature(c)
                ev = c["evidence"]
                text = x["text"]
                for role,letter in (("operation","ж"),("object","щ")):
                    if role=="object" and ev["object"]==ev["operation"]:
                        continue
                    _,a,b = ev[role]
                    text = text[:a]+letter*(b-a)+text[b:]
                check(trial["text"]==text and trial["control"]["selected"] is None and
                      trial["bound"]==r,"schema substitution")
            if actual!=gold:
                errors.add(key)
            hits["structure"].append(actual==gold)
            s = scores["structure"]
            s["total"] += 1
            s["structured"] += gold!=["unknown"]
            s["available"] += any(signature(c)==gold for c in r["candidates"])
            if chosen is None:
                s["abstained" if actual==gold else "missed"] += 1
            else:
                s["chosen" if actual==gold else "wrong"] += 1
            target = query(gold)
            for path,pred in (("frames",query(actual)),("nlu",n["value"] if n["skill"]=="SEARCH_WEB" else None)):
                hits[path].append(pred==target)
                if pred==target:
                    label = "no_web" if target is None else "exact_query" if target else "ask"
                else:
                    label = "false_web" if target is None else "changed" if pred else "missed"
                scores[path][label] += 1
        for path,h in hits.items():
            scores[path].update(exact=sum(h),pairs=sum(h[i] and h[i+1] for i in range(0,len(h),2)))
            check(scores[path]==Counter(off["scores"][name][path]),"transfer recount")
            totals[path].update(scores[path])
    check(errors=={"x02a","x07b","x08a","x09a","x13b"} and
          [totals[k]["exact"] for k in ("frames","nlu","structure")]==[77,49,75],"transfer limits")
    print("I01 SEARCH_WEB: 176 unchanged, 80 open, web projection 77 vs 49, structure 75, wrong 2")


def frames_transfer_v2():
    """Recount paired first turns, exact slots and marked spans without running the parsers."""
    from collections import Counter
    v = ROOT/"verification"
    d = read(E/"frames-transfer-v2.json")
    frozen,v3 = read(E/"frames-transfer.json"),read(E/"frames-v3.json")
    files = {"development":"frames_transfer","extra":"frames_transfer_extra",
             "boundaries":"frames_boundaries","extra_forms":"frames_boundaries_extra"}
    paths = {k:v/(f+".json") for k,f in files.items()}
    sets = {k:read(p) for k,p in paths.items()}
    check(d["stage"]=="development" and d["base"]==sha(E/"frames-transfer.json")
          and d["input"]==frozen["input"]|{k:sha(p) for k,p in paths.items()}
          and d["model"]==frozen["model"] and d["runner"]==sha(v/"frame_boundary_trials.py")
          and d["worker"]==sha(v/"frames_transfer_v2.py") and d["mechanism"]==sha(v/"frame_boundaries.py"),
          "transfer v2 identity")
    modes = d["modes"]
    ids = {x["id"] for group in sets.values() for x in group}
    old = set(v3["modes"]["off"]["rows"])
    check(len(ids)==166 and not ids & old and list(map(len,sets.values()))==[52,28,50,36]
          and set(modes)=={"off","on","transfer_off","transfer_on"},"transfer coverage")
    for mode,m in modes.items():
        name = mode.split("_")[-1]
        rows = m["rows"]
        reference = (frozen if mode.startswith("transfer_") else v3)["modes"][name]["rows"]
        neutral = modes[mode.removesuffix(name)+"off"]
        check(set(rows)==old|ids and all(rows[k]==r for k,r in reference.items())
              and all(dict(r,rank=[])==neutral["rows"][k] and r["rank"]==modes[name]["rows"][k]["rank"]
                      for k,r in rows.items()) and m["scores"]==neutral["scores"],"archived replay and ranks")

    def web(sig):
        return sig[2] if sig[0]=="request" else "" if sig[0]=="clarify" else None

    def signature(c):
        return [c["act"],c["operation"],c["arguments"].get("query"),c["polarity"],
                c["addressee"],c["question"],None]

    correct = {}
    for mode in ("transfer_off","off"):
        m = modes[mode]
        ok = correct[mode] = set()
        total = Counter()
        for name,items in sets.items():
            detail,s = Counter(),Counter()
            hits,common = [],[]
            for i,x in enumerate(items):
                k,text,gold = x["id"],x["text"],x["gold"]
                check(k[-1]=="ab"[i%2] and k[:-1]==items[i^1]["id"][:-1]
                      and x["family"]==items[i^1]["family"],"boundary pair")
                r = m["rows"][k]
                sel = r["selected"]
                check((sel is None)==(r["act"]=="unknown")==bool(r["blockers"]),"selection")
                for c in r["candidates"]:
                    check(c["operation"]=="SEARCH_WEB" or
                          (k=="w22b" and c["operation"]=="SET_TIMER" and sel is None),"operation inventory")
                    if "query" in c["arguments"]:
                        t,a,b = c["evidence"]["query"]
                        check(t=="text" and 0<=a<b<=len(text) and c["arguments"]=={"query":text[a:b]}
                              and c["bindings"]["query"]=="object","literal slice")
                pred = ["unknown"]
                if sel is not None:
                    check(sel==0 and len(r["candidates"])==1 and not r["unbound"]
                          and r["candidates"][sel]["linked"] and len(r["scopes"])==1,"unique frame")
                    pred = signature(r["candidates"][sel])
                detail["total"] += 1
                detail["structured"] += gold!=["unknown"]
                detail["available"] += any(not c["excluded"] and signature(c)==gold for c in r["candidates"])
                if sel is None:
                    detail["abstained" if pred==gold else "missed"] += 1
                else:
                    detail["chosen" if pred==gold else "wrong"] += 1
                hits.append(pred==gold)
                if hits[-1]:
                    ok.add(k)
                want,got = web(gold),web(pred)
                common.append(want==got)
                if want:
                    s["exact_query" if want==got else "changed" if got else "missed_query"] += 1
                s["false_web"] += want is None and got is not None
                observed = set()
                for edge in r.get("boundary",[]):
                    for t,a,b in (edge["anchor"],edge["span"]):
                        check(t=="text" and 0<=a<b<=len(text),"boundary span")
                    if edge["role"] in {"condition","independent","uncertain"}:
                        check(sel is None and not r["candidates"],"no truncated choice")
                    observed.add((edge["role"],*edge["span"][1:]))
                if mode=="off" and "focus" in x:
                    match, = re.finditer(r"(?<!\w)"+re.escape(x["focus"])+r"(?!\w)",text)
                    s["witnesses"] += (x["relation"],*match.span()) in observed
            detail.update(exact=sum(hits),pairs=sum(hits[i] and hits[i+1] for i in range(0,len(hits),2)))
            s.update(web=sum(common),web_pairs=sum(common[i] and common[i+1] for i in range(0,len(common),2)))
            reported = dict(m["scores"][name])
            check(Counter(reported.pop("structure"))==detail and Counter(reported)==s,"boundary recount")
            total.update(s)
        check([total[k] for k in ("web","exact_query","false_web","witnesses")]==
              ([135,86,27,0] if mode=="transfer_off" else [162,86,0,82]),"boundary totals")
    before,after = correct["transfer_off"],correct["off"]
    unseen = [x for group in sets.values() for x in group if "unseen" in x]
    check(len(unseen)==42 and len({x["unseen"] for x in unseen})==34
          and (len(before),len(after))==(133,160) and before-after=={"z05a","z12a","z16b"}
          and [sum(x["id"] in group for x in unseen) for group in (before,after)]==[25,41],
          "paired changes")
    print("Transfer v2: 176 unchanged, 166 search turns, 133 -> 160 exact, 3 regressions, 82/86 witnesses")


def cognitive_data(stage):
    d = read(E/f"cognitive-{stage}.json")
    check(d["stage"]==stage and all(sha(ROOT/"verification"/f)==h for f,h in d["files"].items()),
          "cognitive source pins")
    return d


def cognitive_1():
    d = cognitive_data(1)
    items = read(ROOT/"verification/cognitive_open.json")
    check(len(items)==len(d["rows"])==32,"language coverage")
    for x,r in zip(items,d["rows"],strict=True):
        expected = x["gold"]
        actual = [c["tree"] for c in r["candidates"]]
        check(sorted(map(str,expected))==sorted(map(str,actual)),"reading set")
        state = ("unsupported" if not expected else "ambiguous" if len(expected)>1 else
                 "missing_count" if any(n is None for k,n in expected[0][1]) else "unique")
        check(r["state"]==state and r["selected"]==(0 if state=="unique" else None),"ambiguity")
        for c in r["candidates"]:
            check([[v["name"],v["count"]] for v in c["terms"]]==c["tree"][1],"tree leaves")
            end = c["head"][2]
            for v in c["terms"]:
                t,a,b = v["noun"]
                check(t=="text" and end<=v["span"][1]<=a<b<=v["span"][2]<=len(x["text"])
                      and v["form"] in v["possible_forms"] and x["text"][a:b].isalpha(),"word trace")
                end = v["span"][2]
    check(d["summary"]==dict(gold=36,proposed=36,hits=36,greedy_hits=24,exact=32,
                             greedy_exact=24,false_unique=0),"language scores")
    print("Cognitive 1: 36/36 readings, greedy 24, 32/32 exact sets")


def cognitive_2():
    d = cognitive_data(2)
    items = read(ROOT/"verification/cognitive_dialogues.json")["cases"]
    check(len(items)==24,"dialogues")
    wrong = resolved = 0
    for x,turn,r in zip(items,d["inputs"],d["rows"],strict=True):
        check(x["text"]==turn["text"] and "gold" not in turn,"no oracle")
        first,end = r["first"],r.get("final",r["first"])
        def project(row):
            return [row["state"],row["answer"]]
        check(project(first)+project(end)==x["gold"],"grounded outcome")
        wrong += r["greedy"]["state"]=="answer" and project(r["greedy"])!=x["gold"][:2]
        if "reply" in x:
            check(r["changed"]==r["substitution"]=="stale" and r["replay"]=="consumed","ticket")
            q = first["question"]
            check(q["prompt"] and end["clarification"]["reply"]["quote"]==x["reply"],"bound reply")
            if end["state"]!="invalid_reply" and q["kind"]!="count":
                check(0<len(end["remaining"])<len(first["remaining"]),"useful question")
            resolved += end["state"]=="answer"
        if first["state"]=="answer":
            check(not r["tamper"] and not r["withdrawn"] and not r.get("lost_sense"),"proof controls")
        for a in (first,end):
            if a["state"]!="answer":
                check(a["answer"] is None,"no unsupported answer")
                continue
            ob = a["proof"]["obligation"]
            total = 0
            for step in ob["steps"]:
                records = [f for f in turn["facts"] if f["kind"]=="duration" and
                           f["context"]==turn["context"] and f["name"]==step["name"]]
                check(records and sorted(f["id"] for f in records)==step["ids"] and
                      all(int(f["value"])==step["seconds"] for f in records),"exact evidence")
                total += step["seconds"]*step["count"]
            total *= ob["factor"]
            check(ob["total"]==total and a["answer"]==(total if ob["limit"] is None
                  else total<=ob["limit"]),"independent arithmetic")
    check(d["summary"]==dict(first=24,final=24,greedy=13,unsafe=0,greedy_unsafe=wrong,resolved=resolved)
          and (wrong,resolved)==(11,6),"dialogue totals")
    print("Cognitive 2: 24/24 states and outcomes, six resolved, 11 -> 0 unjustified answers")


def cognitive_3():
    """Rebuild card receipts, available evidence and the arithmetic oracle from the public teacher."""
    d = cognitive_data(3)
    bank = read(ROOT/"verification/cognitive_teacher.json")
    check(len(bank)==len({r["source"] for r in bank})==len({r["name"] for r in bank})==40,
          "lesson independence of keys")
    def fingerprint(x):
        return sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    def exact(a,b):
        return type(a) is type(b) and a==b
    facts = {}
    for key in ("journal","alternative","conflicting"):
        ledger = d[key]
        check(len(ledger)==80,"lesson pairs")
        records = facts[key] = []
        for i,x in enumerate(bank):
            offer,decision = ledger[2*i:2*i+2]
            s,r,c = offer["session"],offer["reply"],offer["card"]
            source = x["source"]+("-alt" if key=="conflicting" else "")
            question = d["conflict_questions" if key=="conflicting" else "questions"][i]
            seconds = x["seconds" if key=="journal" else "alternative"]
            check(s["consent"] is True and s["source"]==source==r["source"] and
                  s["context"]==x["context"] and r["seconds"]==seconds and question["name"]==x["name"]
                  and question["ticket"]==r["ticket"] and x["name"] in question["prompt"],"teacher consent")
            check(c==dict(kind="duration",name=x["name"],value=str(seconds),context=x["context"],
                          source=source,profile="synthetic",expires=100),"card")
            uid = fingerprint([s,r,c])
            check(offer["id"]==uid and offer["step"]=="offer" and decision==dict(
                step="decide",id=uid,source=source,accept=True,when=10,fingerprint=fingerprint(c)),"receipt")
            records.append(dict(c,id=uid,since=10))
    active = facts["journal"]
    check(d["revoked"]==[dict(step="revoke",id=r["id"]) for r in active] and
          d["erased"]==[dict(step="erased",id=r["id"]) for r in active],"withdrawal markers")
    check(d["checks"]==dict(no_consent=[None]*40,transitions=([0,0]+["invalid"]*5)*40),"negative controls")
    streams = d["streams"]
    check(set(streams)=={"confirmed","alternative","before","pending","conflict","conflict_removed",
          "restored","revoked","erased","expired","other_context","other_profile","without_one"}
          and all(len(s)==40 for s in streams.values()),"interventions")
    check(len(d["tests"])==40 and len({t for case in d["tests"] for t in case["tasks"][:2]})==80,
          "novel tasks")
    for i,x in enumerate(bank):
        test = d["tests"][i]
        check(test["tasks"][2]==d["journal"][2*i]["session"]["text"] and
              test["tasks"][2] not in test["tasks"][:2] and test["context"]==x["context"],"separate tasks")
        check(d["retained"][i]==[c["seconds"] for c in bank[:i+1]],"retention")
        for key,rows in streams.items():
            present = key in {"restored","confirmed","alternative","conflict_removed"}
            available = active if present or key=="other_context" else []
            if key=="without_one":
                available = active[:i]+active[i+1:]
            if key=="conflict":
                available = active+facts["conflicting"]
            if key=="alternative":
                available = active[:i]+facts[key][i:i+1]+active[i+1:]
            check(rows[i]["facts"]==fingerprint(d["base"]+available),"information parity")
            prior = 120 if (x["context"]=="home")!=(key=="other_context") else 90
            n = x["alternative" if key=="alternative" else "seconds"]
            total = (3,2,4,3)[i%4]*n+(2,1,1,2)[i%4]*prior
            fits = 2*n+(1+i%2)*prior<=600
            expected = [total,fits,n,prior] if present else [None,None,None,prior]
            for j,(r,want) in enumerate(zip(rows[i]["results"],expected,strict=True)):
                observed = r["memory"]
                check(exact(observed["answer"],want) and exact(r["static"],want)
                      and exact(r["exact"],want if j>=2 else None)
                      and exact(r["disabled"]["answer"],prior if j==3 else None),"four controls")
                if want is None:
                    check(observed["state"]==("conflict" if key=="conflict" else "missing"),"gap reason")
                else:
                    ob = observed["proof"]["obligation"]
                    ids = {uid for step in ob["steps"] for uid in step["ids"]}
                    check(observed["proof"]["wording"]==test["tasks"][j] and ob["total"]==
                          ob["factor"]*sum(t["seconds"]*t["count"] for t in ob["steps"])
                          and (j==3 or available[i]["id"] in ids),"supported outcome")
        check(streams["confirmed"][i]["results"][1]["memory"]["answer"]!=
              streams["alternative"][i]["results"][1]["memory"]["answer"],"threshold intervention")
    check(d["summary"]==dict(lessons=40,retained=820,hits=dict(disabled=0,exact=0,static=80,memory=80),
                             intervals_pp=dict(disabled=[100]*3,exact=[100]*3,static=[0]*3)),"static tie")
    print("Cognitive 3: 40 lessons, 80/80 vs static 80/80, 820 retained, 13 conditions")


def cl2_pin(item):
    return sha256(json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def cl2_1():
    d = cognitive_data("v2-1")
    cases = read(ROOT/"verification/cl2_dialogues.json")
    total = single = extra = turns = 0
    for x,r in zip(cases,d["rows"],strict=True):
        s,b = r["saved"],r["single"]
        h,o,v = s["history"],s["origin"],s["current"]
        check(cl2_pin(s)==r["pin"]==r["continuous"] and o["text"]==x["text"]
              and [t["reply"] for t in h]==x["replies"] and len(h)<=o["limit"],"CL2 resume")
        check(r["rejected"]==[[{"error":"stale"}]*5]*len(h),"CL2 stale")
        for i,event in enumerate(h):
            q = dict(event["before"]["question"])
            ticket = q["ticket"]
            q["ticket"] = cl2_pin(["pending",1,[],{k:v for k,v in q.items() if k!="ticket"}])
            check(ticket==cl2_pin([o,h[:i],q]),"CL2 ticket")
        check(v["state"]==x["state"] and cl2_pin(v["answer"])==cl2_pin(x["answer"]),"CL2 answer")
        hit = b["state"]=="answer" and cl2_pin(b["answer"])==cl2_pin(x["answer"])
        if v["state"]=="answer":
            ob = v["proof"]["obligation"]
            check(ob["total"]==ob["factor"]*sum(t["count"]*t["seconds"] for t in ob["steps"]),
                  "CL2 proof")
            total += 1
            extra += not hit
        single += hit
        turns += len(h)
    check(extra>=6 and d["summary"]==dict(expected=len(cases),answers=total,single=single,
          extra=extra,turns=turns,rejected=5*turns),"CL2 dialogue")
    print("Cognitive Language v2 dialogue",d["summary"])


def cl2_2():
    from random import Random
    from itertools import combinations
    d = cognitive_data("v2-2")
    test = [0,7,14,18,29,33,40,47]
    pool = sorted(set(range(48))-set(test))
    order = pool.copy()
    Random(211).shuffle(order)
    atoms = {str(i)+op:{k for k in range(48) if bool(k//3 & (1<<i))==(op=="!=")}
             for i in range(4) for op in ("=","!=")}
    for j,op in enumerate("<=>"):
        atoms["4"+op] = set(range(j,48,3))
        atoms["4!"+op] = set(range(48))-atoms["4"+op]
    tab = {**atoms,**{a+"&"+b:atoms[a]&atoms[b] for a,b in combinations(atoms,2) if a[0]!=b[0]}}
    def code(pair):
        a,b = pair
        return sum(3*2**i for i in range(4) if a[i]!=b[i])+1+(a[-1]>b[-1])-(a[-1]<b[-1])
    check(list(map(code,d["pairs"]))==test and len(tab)==86,"CL2 class")
    def greedy(space,n):
        pairs = list(combinations(space,2))
        seq = []
        for _ in range(n):
            def differs(k,a,b):
                return (k in tab[a])!=(k in tab[b])
            k = max((x for x in pool if x not in seq),key=lambda x:sum(differs(x,*p) for p in pairs))
            pairs = [p for p in pairs if not differs(k,*p)]
            seq.append(k)
        return seq
    fixed = greedy(tab,7)
    hits = {p:{} for p in ("adaptive","batch","fixed")}
    cost = dict.fromkeys(hits,0)
    for r in d["rows"]:
        s,goal = r["session"],r["target"]
        v = s["saved"]
        o,h,c = v["origin"],v["history"],v["current"]
        p = o["policy"]
        labels = tab[goal]
        seeds = [[next(k for k in order if (k in labels)==y),y] for y in (True,False)]
        check(o["pool"]==pool and o["limit"]==5 and o["seeds"]==seeds and cl2_pin(v)==s["pin"]
              and len(h)<=5 and goal not in hits[p],"CL2 task")
        used = {k for k,y in seeds}
        live = {a for a in tab if all((k in tab[a])==y for k,y in seeds)}
        seq = fixed if p=="fixed" else greedy(live,5) if p=="batch" else []
        for i,event in enumerate(h):
            view = event["before"]
            q = view["question"]
            def yes(k):
                return sum(k in tab[a] for a in live)
            k = (min((x for x in pool if x not in used),key=lambda x:abs(len(live)-2*yes(x)))
                 if p=="adaptive" else next(x for x in seq if x not in used))
            check(len(live)>1 and view["live"]==sorted(live) and k==q["code"]==code(q["pair"])
                  and q["yes"]==yes(k) and q["no"]==len(live)-yes(k) and event["reply"] is (k in labels)
                  and q["ticket"]==cl2_pin([o,h[:i],{a:b for a,b in q.items() if a!="ticket"}]),"CL2 split")
            live = {a for a in live if (k in tab[a])==event["reply"]}
            used.add(k)
        hit = len(live)==1
        check(c["live"]==sorted(live) and goal in live and (hit or len(h)==5)
              and c["state"]==("offer" if hit else "budget"),"CL2 stop")
        if hit:
            check(c["rule"]==goal and s["approval"]==dict(teacher=o["teacher"],consent=True,
                  proposal=cl2_pin([o,h,goal])) and c["proposal"]==s["approval"]["proposal"],"CL2 grant")
        else:
            check("approval" not in s,"CL2 abstain")
        gold = [k in labels for k in test]
        ans = gold if hit else [None]*8
        target = goal if hit else None
        check(r["oracle"]==gold and r["output"]==dict(rule=target,answers=ans) and
              r["static"]==dict(rule=target,live=sorted(live),composition=ans,exhaustive=ans,exact=[None]*8),
              "CL2 inference")
        hits[p][goal] = int(hit)
        cost[p] += len(h)
    for p,out in hits.items():
        n = sum(out.values())
        check(out.keys()==tab.keys() and d["summary"]["paths"][p]==dict(confirmed=n,questions=cost[p],
              transfer=n*8,exhaustive=n*8,composition=n*8,exact=0,oracle=688),"CL2 scores")
        if p!="adaptive":
            diff = [hits["adaptive"][g]-out[g] for g in out]
            rng = Random(212)
            lower = sorted(sum(rng.choices(diff,k=86)) for _ in range(5000))[124]
            check(d["summary"]["paired"][p]==dict(win=diff.count(1),loss=diff.count(-1),
                  lower=lower,net=sum(diff),advantage=sum(diff)>=8.6 and lower>0),"CL2 paired")
    check([s["saved"]["current"]["state"] for s in d["controls"]["rows"]]==["missing","ambiguous","conflict"]
          and d["controls"]["denied"]==[dict(rule=None,answers=[None])]*4,"CL2 uncertainty")
    print("Cognitive Language v2 induction",d["summary"])


def cl2_3():
    def file_pin(item):
        raw = json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n"
        return sha256(raw.encode()).hexdigest()
    d = cognitive_data("v2-3")
    ref = cognitive_data("v2-2")["rows"]
    bank = {(r["session"]["saved"]["origin"]["episode"],r["session"]["saved"]["origin"]["policy"]):r
            for r in ref}
    life,b = d["life"],d["blind"]
    book,out = b["sessions"],b["predictions"]
    check(file_pin(dict(teacher=b["course"]))==book["teacher_sha256"] and
          file_pin(dict(review=b["review"]))==out["review_sha256"] and
          file_pin(book)==out["sessions_sha256"] and file_pin(out)==b["sha256"],"CL2 blind chain")
    check(all(k in d["files"] and d["files"][k]==v for k,v in book["files"].items())
          and book["files"]==out["files"] and len(b["course"])==len(b["review"])==12,
          "CL2 provenance")
    for x,y in zip(b["course"],reversed(b["review"]),strict=True):
        check(y==dict(episode=x["episode"],pairs=d["pairs"]),"CL2 review input")
    for i,(s,row) in enumerate(zip(book["sessions"],out["rows"],strict=True)):
        o = s["saved"]["origin"]
        task = b["course"][i//3]
        src = bank[o["episode"],o["policy"]]
        check(o["episode"]==task["episode"] and o["policy"]==("fixed","batch","adaptive")[i%3]
              and row["session"]==s["pin"]==cl2_pin(s["saved"]) and row["episode"]==o["episode"]
              and row["policy"]==o["policy"] and row["questions"]==len(s["saved"]["history"])
              ==len(src["session"]["saved"]["history"]),"CL2 external sessions")
        if i<33:
            check(task["consent"] and row["output"]==src["output"] and row["static"]==src["static"],
                  "CL2 external control")
        else:
            check(not task["consent"] and "approval" not in s and row["output"]==dict(rule=None,answers=[None]*8)
                  and all(row["static"][k]==[None]*8 for k in ("exact","exhaustive","composition")),
                  "CL2 no consent")
    active = {}
    for i,(event,row) in enumerate(zip(life["events"],life["rows"],strict=True)):
        check(event["parent"]==cl2_pin(life["events"][:i]) and row["pin"]==cl2_pin(life["events"][:i+1])
              and event["op"]==("add" if i<13 else "replace" if i==14 else "revoke"),"CL2 chain")
        if "target" in event:
            del active[event["target"]]
        if "session" in event:
            s = event["session"]
            v = s["saved"]
            o = v["origin"]
            src = bank[o["episode"],"adaptive"]
            check(s["pin"]==cl2_pin(v) and s["approval"]==dict(teacher="lab",consent=True,
                  proposal=cl2_pin([o,v["history"],src["target"]])) and o["policy"]=="adaptive"
                  and o["context"]=="world"+str(i if i<12 else 0),"CL2 provenance")
            active[s["pin"]] = (o["context"],src)
        for j in range(12):
            ctx = "world"+str(j)
            matches = {k:r for k,(key,r) in active.items() if key==ctx}
            state = ("missing","unique","conflict")[len(matches)]
            ans = next(iter(matches.values()))["oracle"] if len(matches)==1 else [None]*8
            check(row["views"][ctx]==dict(state=state,sources={k:r["target"] for k,r in matches.items()},
                  answers=ans),"CL2 retention")
    check(life["rows"][11]["views"]==life["rows"][13]["views"]
          and life["rows"][12]["views"]["world0"]["state"]=="conflict"
          and life["rows"][14]["views"]["world0"]["answers"]!=life["rows"][11]["views"]["world0"]["answers"]
          and life["rows"][15]["views"]["world0"]["state"]=="missing","CL2 interventions")
    check(life["errors"]==[dict(error="rejected")]*6+[dict(error="stale")] and len(b["rejected"])==7
          and all(b["rejected"].values()) and len(out["rows"])==36 and len(life["events"])==16
          and d["summary"]==dict(added=624,retained=528,interventions=384,refused=7,blind=36,file_refusals=7),
          "CL2 rejection")
    print("Cognitive Language v2 lifecycle",d["summary"])


def cl3_eval(tree,bank):
    if type(tree)==int:
        check(0<=tree<6,"CL3 axis")
        return sum(1<<k for k in range(64) if k&(1<<tree)),1<<tree,[]
    if type(tree)==str:
        v,m = bank[tree]
        return v,m,[tree]
    op,l,r = tree
    x,a,u = cl3_eval(l,bank)
    y,b,w = cl3_eval(r,bank)
    check(not a&b,"CL3 support")
    return {"&":x&y,"|":x|y,"^":x^y}[op],a|b,u+w


def cl3_card(r,bank):
    v,m,deps = cl3_eval(r["tree"],bank)
    check(r["id"]==cl2_pin({k:t for k,t in r.items() if k!="id"}) and r["value"]==v and
          r["deps"]==deps,"CL3 dependency")
    bank[r["id"]] = (v,m)
    return m.bit_count()


def cl4_1():
    d = cognitive_data("v4-1")
    items = read(ROOT/"verification/cl4_open.json")
    check(cl2_pin(d["rows"][::-1]) == d["reverse"], "CL4 order")
    counts = [0]*4
    stats = dict(exact=0, greedy=0, extra=0, missing=0, false_unique=0)
    for item, row in zip(items, d["rows"], strict=True):
        text = item["text"]
        g = item["gold"]
        counts[0 if not g else 1 if len(g)>1 else 2 if g[0]["body"] else 3] += 1
        for c in row:
            t = c["obligation"]
            spans = c["grounds"][:-1]
            check(c["wording"] == text and len(spans) == len(t["body"])+1+bool(t["unless"])
                  and all(s["quote"] and s["quote"] == text[slice(*s["span"])] for s in spans), "CL4 spans")
        a = [c["obligation"] for c in row]
        check(len(set(map(cl2_pin,a))) == len(a), "CL4 duplicates")
        stats["missing"] += sum(x not in a for x in g)
        stats["extra"] += sum(x not in g for x in a)
        stats["greedy"] += g == a[:1]
        stats["exact"] += len(g) == len(a) and all(x in g for x in a)
        stats["false_unique"] += len(a) == 1 and a != g
    check(min(counts)>=8 and stats == d["summary"], "CL4 reading")
    print("Cognitive Language v4 readings", counts, stats)


def cl4_2():
    d = cognitive_data("v4-2")
    stats = dict(total=len(d["rows"]), exact=0, oracle=0, wrong_admit=0, consent_wrong=0,
                 questions=0, oracle_questions=0, missed=0, usable=0)
    for row in d["rows"]:
        e = row["expected"]
        stats["usable"] += e["usable"]
        for key, source, score, cost in (("session","input","exact","questions"),
                                         ("reference","structured","oracle","oracle_questions")):
            s = row[key]
            history = s["history"]
            check(s["cost"] == len(history) <= 6 and s["request"] is None and
                  s["episode"] == cl2_pin([s["event"],row[source]["text"]]), "CL4 budget")
            for i, turn in enumerate(history):
                q = turn["question"].copy()
                ticket = q.pop("ticket")
                check(ticket == cl2_pin([s["episode"], i+1, history[:i], q]) and
                      q["proposal"] == cl2_pin(q["choices"]) and
                      turn["reply"] == dict(ticket=ticket,proposal=q["proposal"],value=row[source][q["kind"]]),
                      "CL4 question")
            check(s["saved"] == any(t["question"]["kind"] == "consent" and
                  t["question"]["choices"] == s["tree"] and t["reply"]["value"] is True for t in history)
                  and s["usable"] == (s["status"] == "supported") and (not s["usable"] or s["saved"]),
                  "CL4 approval")
            stats[score] += {k:s[k] for k in e} == e
            stats[cost] += len(history)
        s = row["session"]
        stats["wrong_admit"] += s["usable"] and (not e["usable"] or s["tree"] != e["tree"])
        stats["consent_wrong"] += s["saved"] and not e["usable"]
        stats["missed"] += e["usable"] and not s["usable"]
    c = d["controls"]
    pins = [cl2_pin(r["session"]) for r in c["versions"]]
    check(all(step["conflicts"] == sorted(pins) and list(step["restored"]) == pins[:1] for step in c["steps"])
          and len(c["steps"]) == 2 and len(set(c["failed"])) == 5, "CL4 withdrawal")
    check(stats == d["summary"], "CL4 lessons")
    print("Cognitive Language v4 acquisition", stats)


def cl4_proof(node, expected, context, source):
    pin = node["source"]
    check(node["atom"] == expected, "CL4 conclusion")
    if pin.startswith("context:"):
        check(context[int(pin.split(":")[1])] == expected and not node["children"], "CL4 context")
        return 0
    tree = source[pin]
    subst = node.get("binding", {})
    def instantiate(atom):
        return atom[:2]+[subst.get(x,x) for x in atom[2:]]
    check(instantiate(tree["head"]) == expected and
          all(v.startswith(k[1:]+":") for k,v in subst.items()), "CL4 binding")
    requirements = tree["body"].copy()
    if tree["unless"]:
        sign,*rest = tree["unless"]
        requirements.append(["-" if sign=="+" else "+",*rest])
    depths = [cl4_proof(child, instantiate(atom), context, source)
              for child,atom in zip(node["children"],requirements,strict=True)]
    return 1+max(depths) if depths else 0


def cl4_3():
    d = cognitive_data("v4-3")
    check(len(d["rows"]) >= 8, "CL4 courses")
    arms = {k:[0]*5 for k in ("memory","static","exact","scratch","empty","structured","oracle")}
    errors = dict(lesson_language=0, question_language=0, acquisition=0, reasoning=0, disagreements=0)
    for row in d["rows"]:
        c = row["course"]
        check(all(row["scratch"]["session"][k] == row["book"][-1]["session"][k]
                  for k in ("tree","usable","cost")), "CL4 scratch")
        for lesson,r,s in zip(c["lessons"],row["book"],row["reference"],strict=True):
            actual = r["session"]
            check(cl2_pin(actual) == r["pin"], "CL4 lesson pin")
            errors["lesson_language"] += any(actual.get(k) != s.get(k) for k in ("options","tree","yes","no"))
            errors["acquisition"] += any(s[k] != v for k,v in lesson["expected"].items())
        groups = [q["group"] for q in c["queries"]]
        check(groups.count("transfer") >= 4 and {"join","conflict","withdrawal","literal","paraphrase",
              "exception","unknown_exception"} <= set(groups), "CL4 groups")
        for q,a in zip(c["queries"], row["answers"],strict=True):
            y = q["answer"]
            errors["question_language"] += (a["goal"], a["context"]) != (q["goal"], q["atoms"])
            errors["reasoning"] += a["oracle"] != y
            errors["disagreements"] += a["static"] != a["memory"]
            check(a["revoked"] == [row["book"][i]["pin"] for i in q["withdraw"]], "CL4 revoke")
            if a["memory"] is not None:
                source = {r["pin"]:r["session"]["tree"] for r in row["book"]
                          if r["session"]["usable"] and r["pin"] not in a["revoked"]+a["suspended"]}
                target = a["goal"].copy()
                if not a["memory"]:
                    target[0] = "-" if target[0]=="+" else "+"
                depth = cl4_proof(a["proof"], target, a["context"], source)
                check(q["group"] != "transfer" or depth>=2, "CL4 composition")
            for arm,x in arms.items():
                z = a[arm]
                x[0] += y is not None and z == y
                x[1] += z is not None and z != y
                x[2] += z is None and y is not None
                x[3] += y is None and z is None
                x[4] += q["group"] == "transfer" and z == y
    growth = {}
    for mode in ("narrow","adaptive","full"):
        solved = wrong = retained = questions = 0
        for change in d["changes"]:
            r = change["runs"][mode]
            s = r["book"][1]["session"]
            check(s["cost"] == len(s["history"]) <= 6 and
                  all(x["pin"]==cl2_pin(x["session"]) for x in r["book"]), "CL4 revision")
            check(s["search"]["challenged"] and all(a["memory"] is True for a in r["before"])
                  and all(a["suspended"] == [r["book"][0]["pin"]] and a["memory"] == a["static"]
                          for a in r["after"]), "CL4 suspension")
            if s["usable"]:
                turn = s["history"][-1]
                check(turn["question"]["kind"] == "approve" and turn["question"]["choices"] == s["tree"]
                      and turn["reply"]["value"] is True, "CL4 revision consent")
            questions += s["cost"]
            expected = change["expected"]
            wrong += s["usable"] and s["tree"] != expected
            results = [a["memory"] for a in r["after"]]
            if expected:
                solved += s["usable"] and s["tree"]==expected and results==[True,True,None]
                retained += results[0] is True
            else:
                check(results==[None]*3, "CL4 unsupported extension")
        growth[mode] = dict(solved=solved,wrong=wrong,retained=retained,questions=questions)
    check(dict(arms=arms, errors=errors, growth=growth)==d["summary"], "CL4 score")
    print("Cognitive Language v4 transfer", d["summary"])


def cl4_4():
    d = cognitive_data("v4-4")
    base = cognitive_data("v4-3")
    for key in ("sessions", "result", "control", "extra_sessions", "extended"):
        artifact = d[key]
        check(artifact["pin"] == cl2_pin({k:v for k,v in artifact.items() if k != "pin"})
              and all(h==d["files"][p] for p,h in artifact["files"].items()), "CL4 artifact")
        if artifact["stage"] == "teach":
            for c in artifact["rows"]:
                for book in c["books"].values():
                    check(all(cl2_pin(r["session"]) == r["pin"] for r in book), "CL4 blind sessions")
    for key,prior in (("result","sessions"), ("control","result"), ("extended","extra_sessions")):
        raw = json.dumps(d[prior],ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n"
        check(sha256(raw.encode()).hexdigest() == d[key]["inputs"][1], "CL4 prior file")
    matched = 0
    for ref, row, gold in zip(base["rows"],d["result"]["rows"],d["control"]["rows"],strict=True):
        check(ref["course"]["id"] == row["id"] == gold["id"], "CL4 course")
        for answers in row["modes"].values():
            for a,b,g in zip(ref["answers"],answers,gold["answers"],strict=True):
                check(all(a[k] == b[k] for k in ("memory","static","exact","scratch","empty")) and
                      all(a[k] == g[k]["answer"] for k in ("structured","oracle")), "CL4 blind replay")
                matched += 1
    extra = d["extended"]["rows"]
    for row,ref in zip(extra[:-4],base["changes"],strict=True):
        for m,answers in row["modes"].items():
            check([a["memory"] for a in answers] == [b["memory"] for b in ref["runs"][m]["after"]],
                  "CL4 revision replay")
    check(all(a["memory"] is None and a["static"] is None for row in extra[-4:]
              for answers in row["modes"].values() for a in answers), "CL4 denials")
    check(all(d["failures"].values()) and len(d["failures"])==11 and
          d["summary"] == dict(matched=matched,negative=len(d["failures"]),revisions=len(extra)-4,
          original_wrong=sum(a[0]["memory"] is True for a in d["old"]),
          blocked=sum(map(len,extra[-2]["modes"].values()))), "CL4 blind summary")
    print("Cognitive Language v4 blind",d["summary"])


def cl3_1():
    d = cognitive_data("v3-1")
    found = set()
    sizes = []
    for i,level in enumerate(d["levels"],1):
        keys = set()
        for v,t in level["trees"]:
            val,mask,_ = cl3_eval(t,{})
            check(val==v and mask.bit_count()<=i and v not in keys,"CL3 trees")
            keys.add(v)
        check(found<keys and level["keys"]==cl2_pin(sorted(keys)) and level["cost"]["functions"]==len(keys),
              "CL3 quotient")
        found = keys
        sizes.append(len(keys))
    roots = set()
    for chain in d["chains"]:
        bank = {}
        check([cl3_card(r,bank) for r in chain["records"]]==[2,3,4],"CL3 depth")
        a,b,c = chain["records"]
        roots.add(a["value"])
        check(c["deps"]==[b["id"]] and b["deps"]==[a["id"]] and len(set(chain["added"]))==21
              and {b["value"],c["value"]}<=set(chain["added"])<=found and
              [chain[k]["functions"] for k in ("step","deep")]==[63,72],"CL3 extension")
    check(sizes==[6,51,471,4116] and len(roots)==len(d["chains"])==45 and d["refused"]==[True]*3 and
          d["summary"]==dict(sizes=sizes,chains=45,added=21,rejected=3),"CL3 synthesis")
    print("Cognitive Language v3 space",d["summary"])


def cl3_trace(s,space,goal,bank):
    v = s["end"]
    modes = ("off","static","fixed","batch","look","memory","scratch","scratch2")
    check(s["mode"] in modes and s["pin"]==cl2_pin({k:t for k,t in s.items() if k!="pin"}) and
          v["cost"]["functions"]==len(space) and len(s["turns"])<=s["limit"],"CL3 session")
    live = set(space)
    used = set()
    tests = 0
    for i,(k,y) in enumerate(s["seeds"]+[[t["k"],t["reply"]] for t in s["turns"]]):
        check(type(y)==bool and 0<=k<64 and k not in used and bool(goal>>k & 1)==y,"CL3 reply")
        used.add(k)
        tests += len(live)
        after = {x for x in live if bool(x>>k & 1)==y}
        if i>=2:
            q = s["turns"][i-2]
            check(q["pair"]==[0,k] and q["live"]==cl2_pin(sorted(live)) and q["n"]==len(live)
                  and q["yes"]+q["no"]==len(live) and q["yes" if y else "no"]==len(after),"CL3 split")
        live = after
    check((tests==v["cost"]["tests"] or s["mode"]=="static" and tests<=v["cost"]["tests"]) and
          v["n"]==len(live) and v["live"]==cl2_pin(sorted(live)),"CL3 survivors")
    if len(live)==1:
        value, = live
        x,m,deps = cl3_eval(v["tree"],bank)
        check(x==value==v["value"] and m.bit_count()==v["expanded"] and deps==v["deps"]
              and v["state"]=="offer" and s["proposal"]==cl2_pin([s[k] for k in
              ("course","name","teacher","mode","limit","prefix","seeds","turns","end")]),"CL3 proposal")
        grant = not (value^goal) & sum(1<<j for j in range(64) if j not in {3,12,21,26,37,42,51,60})
        check(s["approval"]==dict(teacher=s["teacher"],proposal=s["proposal"],consent=grant)
              and bool(s["card"])==grant,"CL3 consent")
        if grant:
            c = s["card"]
            check(c["source"]==s["proposal"] and c["tree"]==v["tree"] and c["name"]==s["name"],"CL3 source")
            cl3_card(c,bank.copy())
    else:
        check(not any(s[k] for k in ("proposal","approval","card")) and
              v["state"]==("outside" if not live else "budget" if len(s["turns"])==s["limit"] else "ambiguous"),
              "CL3 uncertainty")
    return used


def cl3_2():
    from random import Random
    from itertools import combinations
    d = cognitive_data("v3-2")
    levels = cognitive_data("v3-1")["levels"]
    full = {v for v,t in levels[-1]["trees"]}
    tiny = {v for v,t in levels[1]["trees"]}
    bits = [cl3_eval(i,{})[:2] for i in range(6)]
    test = [3,12,21,26,37,42,51,60]
    metrics,paired = {},{}
    for i,row in enumerate(d["rows"]):
        if i%6==0:
            bank,prefix = {},[]
        group = row["group"]
        check(group==("base" if i%6<2 else "linked" if i%6<5 else "other"),"CL3 population")
        g = row["target"]
        goal = cl3_eval(g["tree"],{})[0]
        check(goal==g["value"] and goal in full and g["oracle"]==[bool(goal>>k&1) for k in test],"CL3 oracle")
        warm = {v for v,m in bits+list(bank.values())}
        for (x,a),(y,b) in combinations(bits+list(bank.values()),2):
            if not a&b and (a|b).bit_count()<=4:
                warm.update((x&y,x|y,x^y))
        main = row["sessions"][0]
        keys = set()
        for s in row["sessions"]:
            mode = s["mode"]
            key = mode+"-"+str(s["limit"])
            check(s["prefix"]==prefix and s["course"]=="c"+str(i//6) and s["name"]=="t"+str(i%6)
                  and s["seeds"]==main["seeds"] and key not in keys,"CL3 matched prefix")
            keys.add(key)
            space = full if mode.startswith("scratch") else tiny if mode=="off" else warm
            check(not set(test)&cl3_trace(s,space,goal,bank),"CL3 holdout")
            c,v = s["card"],s["end"]
            hit = bool(c) and c["value"]==goal
            ans = [bool(c["value"]>>k & 1) if c else None for k in test]
            check(ans==row["answers"][key],"CL3 prediction")
            good = sum(a is b for a,b in zip(ans,g["oracle"]))
            counts = dict(total=1,hits=int(hit),wrong=int(bool(c) and not hit),
                          proposals_wrong=int(v.get("value",goal)!=goal),correct=good,
                          errors=8-good if c else 0,abstain=0 if c else 8,questions=len(s["turns"]),
                          useless=sum(min(t["yes"],t["no"])==0 for t in s["turns"]),
                          local=v["local"] if c else 0,expanded=v["expanded"] if c else 0,**v["cost"])
            bucket = metrics.setdefault(group,{}).setdefault(key,{})
            for k,n in counts.items():
                bucket[k] = bucket.get(k,0)+n
            if group=="linked":
                paired.setdefault(key,[0]*18)[i//6] += int(hit)
        check(len(keys)==(11 if group=="linked" else 8) and main["mode"]=="memory","CL3 arms")
        prefix.append(main["pin"])
        if main["card"]:
            cl3_card(main["card"],bank)
    check(len(d["rows"])==108 and metrics==d["summary"]["totals"],"CL3 metrics")
    for key,entry in d["summary"]["comparisons"].items():
        diff = [x-y for x,y in zip(paired["memory-7"],paired[key])]
        rng = Random(332)
        lo = sorted(sum(rng.choices(diff,k=18)) for _ in range(5000))[124]
        check(entry==dict(net=sum(diff),delta=diff,lower=lo,
              advantage=sum(diff)>=5.4 and lo>0 and not metrics["linked"]["memory-7"]["wrong"]),"CL3 delta")
    print("Cognitive Language v3 transfer",{k:v["hits"] for k,v in metrics["linked"].items()})


def cl3_3():
    from random import Random
    from itertools import combinations
    d = cognitive_data("v3-3")
    base = cognitive_data("v3-2")["rows"]
    check(len(d["rotation"])==54 and len(d["life"])==18,"CL3 rotation count")
    def prior(i):
        return [r["sessions"][0] for r in base[i*6:i*6+5]]
    delta = [0]*18
    totals = dict(questions=0,wrong_offer=0,correct=0,combinations=0,splits=0,tests=0,hits=0)
    for n,r in enumerate(d["rotation"]):
        i,j = n//3,n%3+2
        old,s = prior(i)[j],r["other"]
        other = prior((i+1)%18)[:j]
        check(old["pin"]==r["restored"] and s["prefix"]==[x["pin"] for x in other]
              and s["seeds"]==old["seeds"] and old["end"]["cost"]["functions"]==s["end"]["cost"]["functions"],
              "CL3 permutation")
        bank = {}
        for x in other:
            cl3_card(x["card"],bank)
        leaves = list(bank.values())+[cl3_eval(a,{})[:2] for a in range(6)]
        space = {v for v,m in leaves}
        for (x,a),(y,b) in combinations(leaves,2):
            if a&b==0 and (a|b).bit_count()<=4:
                space.update((x&y,x|y,x^y))
        goal = old["card"]["value"]
        cl3_trace(s,space,goal,bank)
        hit = s["card"] is not None and s["card"]["value"]==goal
        delta[i] += 1-hit
        totals["questions"] += len(s["turns"])
        totals["hits"] += hit
        totals["wrong_offer"] += s["end"].get("value",goal)!=goal
        if s["card"]:
            totals["correct"] += sum(not ((s["card"]["value"]^goal)>>k&1) for k in (3,12,21,26,37,42,51,60))
        for key in ("combinations","tests","splits"):
            totals[key] += s["end"]["cost"][key]
    rng = Random(332)
    lo = sorted(sum(rng.choices(delta,k=18)) for _ in range(5000))[124]
    check(d["summary"]["transfer"]==dict(totals,delta=delta,lower=lo,advantage=sum(delta)>=5.4 and lo>0),
          "CL3 rotation score")
    for i,trial in enumerate(d["life"]):
        check(not trial["errors"] and trial["denied"]==["dependency","answer","replay"]
              and trial["snapshots"][0]==trial["snapshots"][2],"CL3 revision")
        old = prior(i)
        bank = {}
        for s in old+trial["sessions"]:
            cl3_card(s["card"],bank)
        original = [row["target"]["tree"] for row in base[i*6:i*6+5]]
        ops = "&|^"
        def revised(t):
            if t==original[0]:
                return [ops[(ops.index(t[0])+2)%3],*t[1:]]
            return t if type(t)==int else [t[0],revised(t[1]),revised(t[2])]
        patterns = ("UUUUU","CUBBB","UUUUU","UUBBB","UUUBB","UUUUB","UUUUU","MUBBB")
        for a,(snap,pattern) in enumerate(zip(trial["snapshots"],patterns,strict=True)):
            for j,symbol in enumerate(pattern):
                view = snap["t"+str(j)]
                state = dict(U="unique",B="blocked",M="missing",C="conflict")[symbol]
                v = cl3_eval(original[j] if a<3 else revised(original[j]),{})[0]
                ans = [bool(v>>k&1) for k in range(64)] if symbol=="U" else [None]*64
                check(view["state"]==state and view["answers"]==ans and
                      (symbol!="U" or bank[view["versions"][0]][0]==v),"CL3 revision view")
    check([x["n"] for x in d["probes"]]==[0,0,36,0,164] and
          [x.get("state","question") for x in d["probes"]]==d["summary"]["probes"]==
          ["conflict","outside","question","outside","question"] and
          [d["summary"][k] for k in ("errors","denied","renewed")]==[0,54,90],"CL3 review controls")
    print("Cognitive Language v3 revision",totals)


def cl3_4():
    d = cognitive_data("v3-4")
    base = cognitive_data("v3-2")["rows"]
    book,out = d["book"],d["output"]
    def file_pin(item):
        raw = json.dumps(item,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n"
        return sha256(raw.encode()).hexdigest()
    check(book["schema"]=="cl3-sessions-1" and out["schema"]=="cl3-predictions-1" and
          file_pin(dict(courses=d["courses"]))==book["teacher_sha256"] and
          file_pin(dict(review=d["review"]))==out["review_sha256"] and
          file_pin(book)==out["sessions_sha256"] and file_pin(out)==d["sha256"]
          and book["files"]==out["files"] and all(d["files"][k]==v for k,v in out["files"].items()),
          "CL3 external pins")
    cases = {(x["course"],x["name"]):[a^b for a,b in x["pairs"]] for x in d["review"]}
    predictions = iter(out["rows"])
    matched = denied = total = 0
    arms = [(p,7) for p in ("memory","off","static","fixed","batch","look","scratch","scratch2")]
    arms += [(p,12) for p in ("memory","scratch","scratch2")]
    for i,c in enumerate(book["courses"]):
        for j,sessions in enumerate(c["lessons"]):
            codes = cases.pop((c["id"],sessions[0]["name"]))
            check(codes==[3,12,21,26,37,42,51,60],"CL3 blind holdout")
            for s,(mode,limit) in zip(sessions,arms+([("rotated",7)] if j else []),strict=True):
                r = next(predictions)
                other = book["courses"][1-i] if mode=="rotated" else c
                prefix = [z[0] for z in other["lessons"][:j]]
                check(s["pin"]==cl2_pin({k:v for k,v in s.items() if k!="pin"}) and
                      s["prefix"]==[p["pin"] for p in prefix] and r["mode"]==mode and
                      r["limit"]==s["limit"]==limit and r["prior"]==other["id"] and
                      r["session"]==s["pin"] and r["course"]==c["id"] and r["name"]==s["name"],
                      "CL3 blind provenance")
                card = s["card"]
                if card:
                    bank = {}
                    for p in prefix:
                        if p["card"]:
                            cl3_card(p["card"],bank)
                    cl3_card(card,bank)
                ans = [bool(card["value"]>>k&1) if card else None for k in codes]
                check(r["answers"]==ans and r["approved"]==bool(card),"CL3 prediction")
                total += len(ans)
                if i==2:
                    check(card is None and d["courses"][i]["tasks"][j]["consent"] is False,"CL3 refusal")
                    denied += 1
                else:
                    ref = base[i*6+j]
                    key = mode+"-"+str(limit)
                    if key in ref["answers"]:
                        check(s in ref["sessions"] and ans==ref["answers"][key],"CL3 internal match")
                        matched += 1
    check(not cases and next(predictions,None) is None and len(d["failures"])==8 and all(d["failures"].values())
          and d["summary"]==dict(matched=matched,denied=denied,predictions=total,negative=8,sessions=len(out["rows"]))
          and (matched,denied,total)==(114,11,1224),"CL3 end to end")
    print("Cognitive Language v3 blind",d["summary"])


def passage():
    data = read(E/"passage.json")
    forms = read(E/"forms.json")
    pilot = read(E/"dictation.json")["commands"]
    extra = read(E/"passage-asr.json")
    assets = read(ROOT/"src/skynet/resources.json")
    check(data["base"]=="f4039d9327eeb04e608414658f716a4b52ed0332" and
          data["legacy"]==forms["release"] and data["rules"]==forms["digest"] and
          data["inputs"]=={k:sha(E/(k+".json")) for k in ("dictation","forms","passage-asr")} and
          data["classifier"]==assets["nlu"]["sha256"] and data["modes"]==["rules","svm"] and
          (data["events"],data["plans"],data["calls"])==(16,12,0),"R24 identity")
    rules = {text:label for text,label,_,_ in forms["rows"]}
    values = {text:old[1] for text,_,old,_ in forms["rows"]}
    expected = []
    for text,label,old,_ in forms["rows"]:
        expected.extend([["exact",text,label,*old[:2]],["negated","не "+text,None,"DENY",""]])
    for _,text,goal,heard,observed,_,_ in pilot:
        for group,phrase,skill in (("clean",text,goal),("heard",heard,observed)):
            body = phrase.removeprefix("скайнет ")
            expected.append([group,body,rules.get(body),skill,values.get(body,"")])
    acoustic = extra["rows"]
    check(extra["version"]=="44bc2b619f376070a35059d7f6a06d44934d5c758eaf8bd4b65348e68acfa970"
          and extra["parts"]==["am","conf","graph","ivector"] and extra["small"]==assets["small"]["sha256"]
          and len(acoustic)==len({r[5] for r in acoustic if re.fullmatch("[a-f0-9]{64}",r[5])})==100,
          "R24 separate ASR")
    for r,p in zip(acoustic,pilot):
        check(r[:5]==["pilot",p[0],100,p[1],p[2]] and [r[5],r[7]]==[p[6],p[3]],"R24 WAV")
    for a,b in zip(acoustic[48:74],acoustic[74:],strict=True):
        check(a[:3]==["new","irina",92] and b[:3]==["new","pavel",108] and a[3:5]==b[3:5],"R24 pair")
        text = a[3].removeprefix("скайнет ")
        expected.append(["extra",text,rules.get(text),a[4],""])
    rows = data["rows"]
    check(len(rows)==306 and [r[:5] for r in rows[:-12]]==expected,"R24 labels")
    slots = rows[-12:]
    check(all(r[0]=="slots" and r[2] is None for r in slots) and [r[3:5] for r in slots]==
          [["SET_VOLUME",str(n)] for n in (50,30,80)]+
          [["SET_TIMER",f"поставь таймер на {n} секунд"] for n in (30,300,4800)]+
          [["SET_VOLUME","37"],["SET_TIMER","поставь таймер на 137 секунд"],["SEARCH_WEB","Кварц-17 и лёд"],
           ["SEARCH_YOUTUBE","Вид из окна 2026"],["CREATE_REMINDER","@1777771020 проверить маяк"],
           ["CREATE_REMINDER","@1777770120 сверить архив"]],"R24 arguments")
    for group,text,legacy,skill,value,together,separate in rows:
        status = "ignored" if skill=="DENY" else (
            "review/ASK" if group=="slots" and skill!="SET_TIMER" else "review")
        check(together==separate==status,"R24 review")
    counts = [sum(r[0]==g and r[5].startswith("review") for r in rows)
              for g in ("exact","negated","clean","heard","extra","slots")]
    check(counts==[86,0,24,16,13,12],"R24 counts")
    print("R24 exact, negated, clean, heard, extra, slots",counts,"calls",data["calls"])
    for k in (8,9):
        check(all(r[k][0] in (1500,4000) and r[k][1] for r in acoustic),"R24 endpoint")
        hits = [sum(r[k][1]==r[3] for r in acoustic if r[0]==g and r[4]!="DENY") for g in ("pilot","new")]
        print("R24 archived ASR",k,"exact positives",hits,"by 1500 ms",sum(r[k][0]==1500 for r in acoustic))


def dictation():
    baseline = E/"dictation-48.json"
    d = read(E/"dictation.json")
    check(d["base"]=="84a19d90796722a84bea589e1b9da230b3b2c15d" and
          sha(baseline)=="0097fe13439a29375c4bc91d48582ebe412e44da02087eac8d990c2bc03dd27b" and
          sha256(baseline.read_bytes().replace(b"\n",b"\r\n")).hexdigest()==
          "7cb8f617e3a428162f5346a54021c391ecc86e298b65743959d79879eb102168" and
          d["commands"]==read(baseline),"same wake pilot and WAV hashes")
    direct = [r for r in d["commands"] if r[2]!="DENY"]
    negative = [r for r in d["commands"] if r[2]=="DENY"]
    check(len(direct)==len(negative)==24 and sum(r[2]==r[4] and r[5]=="review" for r in direct)==16 and
          all(r[4:6]==["DENY","IGNORED"] for r in negative) and
          all(r[3].startswith("скайнет ") for r in d["commands"]),"review before execution")
    rows = d["fields"]
    check(len(rows)==14 and [r[0] for r in rows]==["irina"]*7+["pavel"]*7 and
          len({r[4] for r in rows if re.fullmatch("[0-9a-f]{64}",r[4])})==14 and
          [r[2] for r in rows]==["PRESS_ENTER","PRESS_TAB","DICTATION_MODE_OFF","PRESS_ENTER",
                                 "APPEND_DRAFT","APPEND_DRAFT","APPEND_DRAFT"]*2,"field WAVs")
    chosen = [[goal,text.removeprefix("буквально ") if goal=="APPEND_DRAFT" else "",12]
              for voice,text,goal,raw,wav in rows]
    offers = d["current"]["offers"]
    check(d["previous"]["states"]==[["generic",False]]*14 and
          d["previous"]["offers"]==[[skill,value,15] for skill,value,_ in offers] and
          all(n==12 for _,_,n in offers) and len(offers)==14 and
          d["current"]["states"]==[[s,t or rows[i][3],True] for i,(s,t,_) in enumerate(offers)] and
          [i for i in range(14) if offers[i]!=chosen[i]]==[0,1,2,7,8,9] and
          d["chosen"]==chosen+[["APPEND_DRAFT","выключи диктовку",12]],"owner corrections")
    names = ["cancel","device","mode","epoch","generation","expired","after_review","field_aba",
             "other_skill","empty","mixed","newline","oversize","control","non_field","disabled"]
    check(d["guards"]==[list(r) for r in zip(names,["late_voice"]*6+["changed","stale_target"]+
          ["late_voice"]*7+["disabled_or_unresolved"])],"field revocations")
    for origin in ("source","exe"):
        r = read(E/(origin+".json"))["dictation"]
        check([r["heard"],r["wav"]]==rows[2][3:] and
              r["permits"]==[[choice,True,True,True,True] for choice in ("cancel","timeout","accept")] and
              r["observations"]==[["APPEND_DRAFT",r["heard"],True],False,[False,True,True]]*3 and
              r["journal"]==[["DICTATION_MODE_OFF","SUCCEEDED"]],"dictation control "+origin)
    path = E/"live/dictation-49.json"
    live = read(path)
    check(sha(path)=="578f94da146a20713995908740e5b93c709aa99f723201613afe539032f860ca" and
          live["source"]==sha(ROOT/"verification/editor_fixture.cpp") and
          live["binary"]==read(E/"live/editor-child.json")["binary"] and
          live["driver"]==sha(ROOT/"verification/dictation_live.py") and
          live["trial"]==sha(ROOT/"verification/dictation.py") and
          live["complete"] and live["qt_closed"] and live["exit"]==0 and
          live["destroyed"]==[True]*3,"offscreen child closed")
    states = [["",0,0],["",0,0]]
    journal,observed = [],[]
    for i,base in enumerate((0,7)):
        samples = [rows[base+k][:2]+rows[base+k][3:] for k in (4,0,1,2)]
        check(live["samples"][i]==samples,"synthetic field speech")
        journal.append(["DICTATION_MODE_ON","SUCCEEDED"])
        line = "Доброе утро!"
        end = line+("\r" if i else "\r\n")
        literal = end+"\tвыключи диктовку"
        for j,skill,value,allow in [(0,"APPEND_DRAFT","",False),(0,"APPEND_DRAFT",line,True),
                (1,"PRESS_ENTER",end,True),(2,"PRESS_TAB",end+"\t",True),
                (3,"APPEND_DRAFT",literal,True),(3,"DICTATION_MODE_OFF",literal,True)]:
            if allow:
                journal.append([skill,"SUCCEEDED"])
            n = len(value.encode("utf-16-le"))//2
            states[i] = [value,n,n]
            observed.append([i,j,["APPEND_DRAFT",samples[j][2],True],skill,allow,states.copy(),"DENIED"])
    check(live["rows"]==observed and live["journal"]==journal,"text, caret, other field and replay")
    print("Dictation: 8/14 unaided in both, 6 local overrides, 16 guards. Windows: 8 edits, 2 declines, 12 replays denied")


def released_forms():
    data = read(E/"forms-47.json")
    rows = data["rows"]
    check(data["release"]=="069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba" and
          data["digest"]=="4fb7a9911ddd3bbc34e8c57b4cc25c9a31dc6d5aa9f5aee9c4973ac18ec7fa0b" and
          data["runner"]==sha(ROOT/"verification/legacy_forms.py") and
          data["prefixes"]==["не ","он сказал ","если нужно "] and
          sha256(json.dumps([r[:2] for r in rows],ensure_ascii=False).encode()).hexdigest()
          =="ddaa38fce44b55e2b30c33f9c7fb158e946f4f7c7459f2399697b700bb16823d","0.8.9 table")
    check(len(rows)==86 and len({r[1] for r in rows})==15 and all(a[:2]==b[:2] for _,_,a,b in rows)
          and sum(a[0]==s for _,s,a,b in rows)==66 and sum(a[0]=="DENY" for _,_,a,b in rows)==19
          and [(t,s,b[0]) for t,s,a,b in rows if b[0] not in ("DENY",s)]
              ==[("остановись","STOP_LISTEN","STOP_TALKING")]
          and not any(a[2] for _,_,a,b in rows) and [t for t,s,a,b in rows if b[2] and b[3]==s]
              ==["начни трек заново","громкость вверх"],"release baseline")
    stop = ["ASK","STOP_LISTEN","verified",False,False]
    held = ["DENIED",None,"no_playback",True]
    check(data["standby"]==[dict(rows=[["остановись",*held,False],["стоп",*stop],["хватит",*stop],
          ["замолчи",*held,True],["перестань слушать",*stop]],journal=[["STOP_LISTEN","SUCCEEDED"]]*3)]*2,
          "standby baseline")
    print("0.8.9 exact forms vs build47: 66 matched, 19 denied, 1 changed intent")
    new = read(E/"forms.json")
    check(all(data[k]==new[k] for k in ("release","path","digest","runner","prefixes")) and
          [r[:2] for r in new["rows"]]==[r[:2] for r in rows],"same 0.8.9 inputs")
    for text,skill,plain,full in new["rows"]:
        check(plain==full and plain[2:]==[None,None],"rule/model "+text)
        if text=="остановись":
            check(full[:2]==["STOP_TALKING","context"],"defer choice")
        else:
            check(full[0]==skill,"release command "+text)
    check(new["standby"]==[dict(rows=[["остановись",*stop],["стоп",*stop],["хватит",*stop],
          ["замолчи",*held,True],["перестань слушать",*stop]],journal=[["STOP_LISTEN","SUCCEEDED"]]*4)]*2,
          "standby short stop")
    for origin in ("source","exe"):
        d = read(E/(origin+".json"))["short_stop"]
        check((d["idle"],d["stale"],d["heard"],d["both"])==
              ("no_audio","DENIED","скайнет остановись","ambiguous_stop") and
              d["journal"]==[["STOP_LISTEN","SUCCEEDED"],["STOP_TALKING","SUCCEEDED"]] and
              [s for s,n,r in d["timers"] if 0<n<=60 and r=="SUCCEEDED"]==
              ["выключи таймер","удали таймер"] and len(d["timers"])==2,"stop ownership "+origin)
    keys = read(E/"experience.json")["keys"]
    values = ["Я"+"\r\n"*i for i in range(5)]
    values.extend([values[-1]+tail for tail in ("\t","\t\t","\t","\tввод","\tввод остановись",
                   "\tввод остановись громкость вверх","\tввод остановись громкость вверх удали таймер")])
    values.append(values[-1])
    labels = (["DICTATION_MODE_ON"]+["PRESS_ENTER"]*4+["PRESS_TAB"]*2+["PRESS_BACKSPACE"]+
              ["APPEND_DRAFT"]*4+["DICTATION_MODE_OFF"])
    check(keys["writes"]==11 and keys["stale"]=="DENIED" and len(keys["negatives"])==6 and
          [r[1:] for r in keys["rows"]]==[[s,t,"SUCCEEDED","DENIED"] for s,t in zip(labels,values)],
          "dictation scope and repeat")
    print("0.8.9 forms: 85 matching static labels, 1 contextual stop. 11 synthetic edits")


def level_cycle(cycle,voice,*,physical=False):
    skills = ["SET_VOLUME","MUTE","UNMUTE","VOLUME_DOWN","VOLUME_UP","SET_VOLUME"]
    messages = ["Громкость установлена.","Звук выключен.","Звук включён.","Сделала тише.",
                "Сделала громче.","Громкость установлена."]
    phrases = ["громкость девяносто девять","выключи звук","включи звук","тише","громче","громкость сто"]
    check([text for v,h,n,text in cycle["inputs"] if v==voice and re.fullmatch("[a-f0-9]{64}",h)
           and 3200<n<400000]==phrases and len(cycle["inputs"])==6 and
           len({x[1] for x in cycle["inputs"]})==6,"level transcripts")
    check([r["skill"] for r in cycle["rows"]]==skills and cycle["roles_unchanged"] is True and
          cycle["journal"]==[[s,"SUCCEEDED"] for s in skills] and cycle["elapsed_ms"]>0,"level journal")
    before = [1.,False]
    requests = set()
    for i,(r,n) in enumerate(zip(cycle["rows"],[99,99,99,98,99,100])):
        target = [before[0] if i in (1,2) else n/100,i==1]
        after = r["after"]
        proof = r["proof"]
        check(r["before"]==before and r["target"]==target and r["replay"]=="stale" and
              len(after)==2 and after[1] is target[1] and abs(after[0]-target[0])<.002 and
              (i not in (1,2) or before[0]==after[0]) and r["message"]==messages[i],"observed volume")
        check(proof["schema"]=="HWA02_ACTION_RESULT_V1" and proof["code"]=="verified" and
              proof["status"]=="SUCCEEDED" and proof["effect"]==proof["verification"]=="VERIFIED"
              and not proof["output"] and all(re.fullmatch("[a-f0-9]{64}",proof[k+"_fingerprint"])
              for k in ("request","policy")),"volume proof")
        requests.add(proof["request_fingerprint"])
        before = after
    check(before==[1.,False] and cycle["restored"] is True and len(requests)==6,"return and requests")
    if not physical:
        check(cycle["writes"]==[["scalar",.99],["mute",1],["mute",0],["scalar",.98],
                                ["scalar",.99],["scalar",1.]],"endpoint writes")


def levels():
    report = read(E/"levels.json")
    check(report["physical"] is False and len(report["cycles"])==2 and
          report["runner"]==sha(ROOT/"verification/volume_trials.py"),"synthetic volume trials")
    for cycle,voice in zip(report["cycles"],("irina","pavel")):
        level_cycle(cycle,voice)
    cases = report["cases"]
    check([r[0] for r in cases]==["round","floor","ceiling","mute","step","device","level","cancel",
                                "ignored","moved","lost","unmuted"],"level boundaries")
    for i,(case,before,after,writes,status,code,retry,journal) in enumerate(cases):
        expected = "SUCCEEDED" if i<3 else "DENIED" if i<8 else "UNKNOWN"
        check(status==expected and before==["B",(.424,.003,.997)[i] if i<3 else .41,True]
              and journal==([] if expected=="DENIED" else [["VOLUME_DOWN" if i==1 else "VOLUME_UP",expected]]),
              "volume safety")
        if i<3:
            level = [.43,0.,1.][i]
            check(writes==[["scalar",level]] and abs(after[1]-level)<.000001 and after[2] is True and
                  code=="verified" and retry is None,"rounding")
        elif i<8:
            check(not writes and retry is None and code==("stale" if i==7 else "stale_target"),"withdrawal")
        else:
            check(writes==[["scalar",.42]] and retry=="disabled_or_unresolved" and
                  code==("executor_exception" if i==10 else "verification_not_accepted") and
                  after[0]==("A" if i==9 else "B") and abs(after[1]-(.41 if i==8 else .42))<.000001
                  and after[2]==(i!=11),"UNKNOWN after dispatch")
    cleanup = report["cleanup"]
    check([r[0] for r in cleanup]==["muted","level","returned","intervention","switched"] and
          [r[4] for r in cleanup]==[[["mute",0],["scalar",1.]],[["scalar",1.]],[],[],[]] and
          all(r[2]==["B",1.,False] and r[3]=="restored" for r in cleanup[:3]) and
          all(r[2]==r[1] and r[3]=="held" for r in cleanup[3:]),"volume cleanup")
    print("Volume: 12 synthetic audio inputs, 12 boundaries and 5 cleanup trials, no device")


def outputs():
    # Bound to this recorded machine. Replay on another PC may have different assignments.
    for source in ("source","exe"):
        row = read(E/(source+".json"))["outputs"]
        check(row==dict(active=6,roles=[0,0,2],unchanged=True,
                        previews=[[False,True,"cancelled"],[True,False,"cancelled"]]),"Windows defaults")
    report = read(E/"experience.json")["outputs"]
    check(report["source"]=="synthetic roles" and report["distinct"]==4 and
          report["saved"]==["B","A",False],"endpoint identity and permission")
    rows = report["rows"]
    check([r[0] for r in rows]==["separate","coupled","speakers","calls","calls only","split","foreign",
          "unchanged","permission","missing","legacy","volume","changed","unplug","cancel","error",
          "outside","lost","drift"],"role cases")
    check([i for i,r in enumerate(rows) if r[2]]==[3,4,8] and
          [r[1] for r in rows]==["AAC","AAC","BBC","AAC","BBC","ABC","DDC","BBC"]+["AAC"]*11,
          "role inputs")
    both = [[0,"B"],[1,"B"]]
    check([r[4] for r in rows]==[both,both[:1],[[0,"A"],[1,"A"]],both+[[2,"B"]],[[2,"B"]]]+
          [[]]*10+[both,both[:1],both[:1],both],"role writes")
    check([r[5] for r in rows]==["BBC","BBC","AAC","BBB","BBB","ABC","DDC","BBC","AAC","AAC","AAC",
          "AAC","AAD","AAC","AAC","BAC","BAD","BAC","BBD"],"role observations")
    check([r[6] for r in rows]==["SUCCEEDED"]*5+["DENIED"]*10+["UNKNOWN"]*4 and
          [r[7] for r in rows]==["verified"]*5+["unknown_output"]*2+["unchanged","stale_target"]+
          ["output_missing"]*2+["stale_target"]*3+["stale"]+["executor_exception"]*3+
          ["verification_not_accepted"],"role results")
    audio = report["audio"]
    check(audio["writes"]==[["scalar",.35],["scalar",.42],["mute",1],["mute",0],
                            ["scalar",.37],["scalar",1.],["scalar",.9]],"volume writes")
    levels = audio["rows"]
    check([r[2] for r in levels]==[["B" if i==6 else "A",n,i==2] for i,n in
          enumerate((35,42,42,42,37,37,37,41,100,100,90))] and
          [r[3] for r in levels]==["SUCCEEDED"]*5+["DENIED"]*3+["SUCCEEDED","DENIED","SUCCEEDED"] and
          [r[4] for r in levels]==["verified"]*5+["stale_target"]*3+["verified","unchanged","verified"],
          "volume observations")
    check([r[1] for r in report["journal"]]==["SUCCEEDED"]*5+["REVIEWED"]*4+["SUCCEEDED"]*7 and
          [r[0] for r in report["journal"][9:]]==["VOLUME_DOWN","VOLUME_UP","MUTE","UNMUTE",
          "SET_VOLUME","SET_VOLUME","VOLUME_DOWN"],"audio journal")
    print("Windows output previews cancelled in source and EXE. Synthetic switches 19, levels 11")


def turns():
    cmd = "поставь таймер на пять минут"
    for src in ("source","exe"):
        check(read(E/(src+".json"))["turns"]==[[False,5,"",False],[True,9,cmd,True]],"late PCM")
    flow = read(E/"experience.json")["turns"]
    check(flow["expired"]=="IGNORED" and flow["events_before_question"]==0,"expired turn")
    check(flow["callback"]==[["normal",cmd,[cmd],True],["cutoff","",[],True],
          ["cancel","cancelled",[],True],["overflow","input_overrun",[],True],
          ["changed","changed",[cmd],True]],"capture closure")
    check(flow["limits"]==[[name,s,s*1000] for name,s in zip(("silence","click","old sound","low",
          "noise","disabled","exact","late"),(2,2,2,2,9,2,9,2))],"extension limits")
    rows = flow["rows"]
    check(len(rows)==len({r["sha"] for r in rows})==16 and
          all(re.fullmatch("[0-9a-f]{64}",r["sha"]) for r in rows),"timing PCM")
    phrases = [("громкость сорок два процента",3800),("поставь таймер на два часа тридцать минут",2900),
               ("напомни через минуту проверить чай",2900),("не открывай блокнот",3700)]
    check([(r["voice"],r["phrase"],r["delay_ms"]) for r in rows]==
          [(v,p,d) for v in ("irina","pavel") for p,t in phrases for d in (0,t)],"shift pairs")
    for r in rows:
        eligible = not r["phrase"].startswith("не ")
        target = [5,r["phrase"],eligible]
        if not r["delay_ms"]:
            check(r["old"]==r["fixed"]==r["extend"]==target,"early voice")
        else:
            check(r["old"][0]==5 and (eligible or not r["old"][2]) and
                  r["fixed"]==[5,"",False] and r["extend"]==[9,*target[1:]],"late voice")
    late = [r for r in rows if r["delay_ms"] and not r["phrase"].startswith("не ")]
    check(all(r["old"][1]!=r["phrase"] for r in late) and
          [r["old"][1] for r in late if r["old"][2]]==["громкость сорок","поставь таймер на два часа",
          "напомни через минуту проверить","громкость сорок","напомни через минуту проверить"],"old prefixes")
    print("Late synthetic commands: 5 truncated offers, 0 strict offers, 6 extended exact offers")


def personal():
    for src in ("source","exe"):
        d = read(E/(src+".json"))["personal"]
        check(d==dict(transcript="пора учиться",lesson="LEARNED",permission="windows",page=2,
                      journal=[["START_LEARNING","SUCCEEDED"]],duplicate="DENIED",after_erase="DENIED"),
              "memory page and single consent")
    flow = read(E/"experience.json")["personal"]
    check(flow["source"]=="synthetic devices" and flow["disabled_model"] is True and
          flow["lesson"]==[[False,True,True],[True,True,True]] and flow["writes"]==[32] and
          flow["journal"]==[["VOLUME_DOWN","SUCCEEDED"]],"personal correction")
    allowed = ["START_LEARNING","VOLUME_UP","VOLUME_DOWN","MUTE","UNMUTE","AUDIO_OUTPUT_HEADPHONES",
               "AUDIO_OUTPUT_SPEAKERS","AUDIO_OUTPUT_TOGGLE","MUSIC_PLAY","MUSIC_PAUSE","MUSIC_NEXT",
               "MUSIC_PREV","MUSIC_RESTART"]
    groups = read(E/"exe.json")["owners"]["groups"]
    check(flow["routes"]==allowed and flow["refused"]==sorted(
          set(groups["windows"]+groups["observe"])-set(allowed)) and len(flow["refused"])==33,
          "personal scope")
    check(flow["denied"]==[["context","stale"],["other context","unsupported"],["suffix","unsupported"],
          ["negation","unsupported"],["disabled","disabled_or_unresolved"],["expired","changed"],
          ["new endpoint","stale_target"],["modified pending","evidence"],["modified stored","evidence"],
          ["conflict","conflict"],["spoken yes","expired_or_untrusted"],["spent","stale"],
          ["duplicate","stale"],["erased","stale"],["after restore","unsupported"]],"personal refusals")
    print("Owner corrections: 13 plans, 33 forbidden labels, 15 denials. Qt page change in source and EXE")


def addresses():
    for src in ("source","exe"):
        row = read(E/(src+".json"))["addresses"]
        check(row==dict(local="SUCCEEDED",public="network_disabled",cancelled=True,spoken_address=False,
                        dialogs=[["wttr.in",True,True],["api.ipify.org",True,True]],journal=[["START_LEARNING","SUCCEEDED"],["SHOW_IP","SUCCEEDED"]]),"offline IP")
    cases = ["weather","ip","cancel","late","expire","disable","settings","failure","voice","exit","corrupt"]
    comparison = read(E/"experience.json")["responsive"]
    check(comparison==dict(base="8752c7230326d54a699b4709777a809a4753c4c9",
                           previous=dict(initial="SUCCEEDED",calls=[[True,False]]),
                           current=dict(initial="WAITING",calls=[[False,True]])),"response ordering")
    actual = read(E/"experience.json")["remote"]
    expected = []
    for case in cases:
        good = case in ("weather","ip","voice")
        expected.append(dict(case=case,state="SUCCEEDED" if good else "UNKNOWN",callbacks=1,
                             shown=int(good),qt=True,timer=True,repeat="consumed",speech=int(case in ("weather","ip"))))
    check(actual==expected,"delayed reads")
    print("Qt offline: 11 background reads, 11 timer notifications, 8 suppressed, 2 consent refusals per build")
    flow = read(E/"experience.json")["addresses"]
    rejected = ["cancel","permission","spoken","destination"]
    bad = ["redirect","html","short","private","loopback","multicast","two","long",
           "empty","ipv6","invalid","timeout"]
    expected = [[name,"DENIED",0] for name in rejected]
    expected.extend([name,"UNKNOWN",i] for i,name in enumerate(bad,1))
    expected.append(["ok","SUCCEEDED",13])
    check(flow["transport"]=="synthetic" and flow["rows"]==expected and flow["changed"]=="UNKNOWN" and
          flow["persisted"] is False and [scope for _,scope in flow["scopes"]]==
          ["local"]*4+["public"]*3+["deny"]*8,"IP scope and single submission")


def alternative_counts(data):
    """Count complete (skill, argument) pairs, including incorrect and unwanted candidates."""
    seen = set()
    counts = {}
    for i,r in enumerate(data):
        group = ("direct","control","challenge")[i//32]
        check(group==r["group"] and (r["gold"] is not None)==(group=="direct") and
              r["voice"]==("irina","pavel")[i%2] and r["text"]==data[i-i%2]["text"] and
              r["gold"]==data[i-i%2]["gold"] and re.fullmatch("[a-f0-9]{64}",r["wav"]),"paired trial")
        seen.add((r["text"],r["voice"]))
        segments = [s for s in r["segments"] if any(t for t,_ in s)]
        names = [t for t,_ in segments[0]] if len(segments)==1 else []
        check(len(names)<=8 and names==[t for t,v in r["variants"]],"segment boundary")
        best = r["primary"]
        gold = r["gold"]
        candidates = [v for _,v in r["variants"] if v]
        unique = candidates[0] if candidates and all(v==candidates[0] for v in candidates) else None
        stats = counts.setdefault(group,[0]*9)
        for j,item in enumerate((best,r["variants"][0][1] if names else None,best or unique)):
            stats[2*j] += int(item is not None and item==gold)
            stats[2*j+1] += int(item is not None and item!=gold)
        stats[6] += int(gold is not None and gold in candidates)
        stats[7] += int(any(v!=gold for v in candidates))
        stats[8] += int(len(r["segments"])>1)
    check(len(data)==len(seen)==96,"scope sample")
    return counts


def alternatives():
    rows = read(E/"alternatives.json")
    result = alternative_counts(rows)
    check(result==dict(direct=[16,0,17,0,29,0,29,0,7],control=[0]*8+[4],challenge=[0]*8+[3]),
          "alternative transcripts")
    check(all(r["gold"][0]=="SHOW_IP" and not r["primary"] for r in rows[:16])
          and all(r["primary"]==r["gold"] for r in rows[16:32]),"scope concentration")
    early = read(E/"alternatives-early.json")
    pairs = early["pilot"]
    check(len(pairs)==64 and all((a["text"],a["voice"],a["wav"],a["gold"])==
          (b["text"],b["voice"],b["wav"],b["gold"]) for a,b in zip(pairs,rows)),"matched pilot")
    lost = [(a["text"],a["voice"]) for a in pairs if not a["variants"]]
    check(lost==[(t,v) for t,v,s in early["segments"]] and len(lost)==11 and
          sum(r["gold"] is not None and not r["variants"] for r in pairs)==7 and
          all(len(s)==2 and s[0]["alternatives"][0]["text"] and
              not s[1]["alternatives"][0]["text"] for _,_,s in early["segments"]),"early returns")
    print("Synthetic direct 16, first of eight 17, unique supplement 29 / 32. Controls 0 / 64")


def repair():
    data = read(E/"repair.json")
    rows = data["rows"]
    check(len(rows)==64 and data["events"]==data["external"]==0 and
          len({r["pcm"] for r in rows})==64,"endpoint inputs")
    copies = []
    for i,r in enumerate(rows):
        check((r["text"],r["gold"])==(rows[i-i%2]["text"],rows[i-i%2]["gold"]) and
              (r["voice"],r["noise"],r["standby"])==(("irina",False,False),("pavel",True,True))[i%2] and
              bool(r["gold"])==(i<32),"paired endpoint")
        a,b = r["basic"],r["edit"]
        check(not a["options"] and a["status"] in ("REVIEW","IGNORED") and len(b["options"])<=8 and
              b["status"] in ("IGNORED","CORRECTION","REVIEW"),"route")
        for t in (a,b):
            check((t["intent"]==r["gold"] and r["gold"] and t["phrase"]) if t["status"]!="IGNORED" else
                  t["phrase"] is None and t["intent"] is None,"unexpected candidate")
        check((a["status"]=="REVIEW")==(b["status"]=="REVIEW"),"changed primary")
        if b["status"]=="CORRECTION":
            check(b["phrase"] in [v.removeprefix("скайнет ") for v in b["options"]],"invented reading")
            copies.append(r["gold"])
    check(sum(r["basic"]["status"]=="REVIEW" for r in rows)==20 and
          copies==[["SHOW_IP","local"],["OPEN_URL","yandex"]],"accepted and editable")
    check(data["guards"]==dict(
        denied=["negative","negative option","conflict","address added","address lost","destination",
                "opposite","missing","scope","uncertain","unsafe","empty","overflow","control","already valid"],
        stale=["cancel","generation","context","device","echo","timeout","disabled","mismatch","new input"]),
        "correction refusals")
    for run in ("source","exe"):
        d = read(E/(run+".json"))["correction"]
        check(d["choices"]==[[name,i!=0,i!=0,"Отмена"] for i,name in enumerate(
            ("Отмена","Отмена","Исходный текст","Другой вариант"))] and d["first"]!=d["other"] and
            d["other"]=="покажи мой внешний ай пи адрес" and
            d["submitted"]=="network_disabled" and d["external"]==0,"Qt correction")
    print("Endpoint review 20 / 32 and 2 editable. Controls 0 / 32. Qt draft only")


def replay():
    data = read(E/"replay.json")
    prior = read(E/"disputes.json")
    check(data["disputes"]=={k:prior[k] for k in ("timers","crashes","refusals","degraded")}
          and data["ownership"]==read(E/"contracts.json.gz")["ownership"]
          and data["rejected"]==read(E/"source.json")["owners"]["rejected"],"R01 baseline")
    cuts = [
        ("before_arm",[], ""),
        ("before_call",["ARMED"], ""),
        ("in_call",["ARMED"], "C"),
        ("after_effect",["ARMED"], "C+"),
        ("receipt_staged",["ARMED"], "C+"),
        ("committed",["SUCCEEDED"], "C+"),
    ]
    check(len(data["cuts"])==len(cuts),"R01 cuts")
    for i,(cut,before,trace) in enumerate(cuts):
        states = [["UNKNOWN"],["UNKNOWN"],["REVIEWED"]] if before==["ARMED"] else [before,before]
        boots = [dict(state=state,trace=trace,replay=["invalid","consumed","stale"],
                      blocked=["disabled_or_unresolved"]*4 if state==["UNKNOWN"] else []) for state in states]
        check(data["cuts"][i]==dict(cut=cut,exit=90+i,before=before,trace=trace,boots=boots,
                                   calls=trace.count("C"),effects=trace.count("+")),"R01 "+cut)
    controls = []
    for mode,code in (("verified","verified"),("unverified","verification_not_accepted"),
                      ("lost_reply","executor_exception")):
        ok = mode=="verified"
        controls.append(dict(mode=mode,code=code,trace="C+",denied=15,grant=["DENIED","grant_unavailable"],
                             status="SUCCEEDED" if ok else "UNKNOWN",message="Сделала громче." if ok else
                             "Результат не подтверждён. Повтор не выполнялся."))
    check(data["controls"]==controls,"R01 grants and messages")
    stops = []
    for mode in ("verified","bad_file","timer","queue"):
        row = dict(mode=mode,signals=["0a"],exit=0,files=int(mode=="verified"))
        if mode in ("timer","queue"):
            row.update(path="close",reply=None,external=[],hold="unknown" if mode=="timer" else "UNKNOWN")
        else:
            status = "SUCCEEDED" if mode=="verified" else "UNKNOWN"
            row.update(path="WAITING",hold="external",reply=status,
                       external=[["VOLUME_UP","UNKNOWN"],["STOP_RECORDING",status]],
                       message="Запись завершена. Файл в папке профиля." if mode=="verified" else
                       "Завершение записи не подтверждено. Проверьте процесс, файл в профиле и диагностику.")
        stops.append(row)
    check(data["stops"]==stops,"R01 stop and hold")
    print("R01: 6 process cuts, 16 reopens, 3 contested grants, 4 synthetic stops")


def disputes():
    m = read(E/"disputes.json")
    trials = [(point,1001) for point in ("before_call","returned","observed","receipt_before_commit","committed")]
    trials.append(("returned",1300))
    check(len(m["timers"])==12,"timer interruption count")
    for row,(action,point,now) in zip(m["timers"],[(k,p,n) for k in ("SET","CANCEL") for p,n in trials]):
        generation = int(action=="CANCEL")+int(point!="before_call")
        observed = ["нет активного","срок истёк" if now>=1300 else "активен","отменён"][generation]
        held = point=="before_call" or (action=="SET" and now==1300)
        status = "NONE" if point=="committed" else "SUCCEEDED"
        boots = [["UNKNOWN","unknown",observed]]*2 if held else [
            [status,"нет открытых операций",observed],["NONE","нет открытых операций",observed]]
        check(row==dict(action=action,cut=point,now=now,exit=89,generation=generation,
                        boots=boots,duplicate="consumed",blocked=held),"timer evidence")
    check(all(s in m["degraded"] for s in ("напоминания","Windows","звуковой выход","команд — 1")) and
          len(m["degraded"])<=400,"partial observations")
    for mode in ("source","exe"):
        reports = read(E/(mode+".json"))["health"]
        check([r["phase"] for r in reports]==["restart","unknown"],"two phases")
        for r,notice in zip(reports,("Перезапустите","Ручное снятие блокировки недоступно")):
            check(r["generation"]==0 and r["blocked"]=="disabled_or_unresolved" and
                  notice in r["spoken"] and r["spoken"].startswith("Новые действия заблокированы.") and
                  len(r["spoken"])<=400 and r["volume"].startswith("прочитана") and
                  r["outputs"]=="проверено назначений — 3" and r["wave"]["frames"]>0 and
                  r["wave"]["rate"]==16000 and 0<r["wave"]["peak"]<=32768,"spoken health")
    print("timer: 12 process exits, 24 restarts, 3 persistent holds, Qt and PCM in source and EXE")
    history = ["UNKNOWN","REVIEWED_UNCHANGED"]
    check(m["legacy"]==dict(count=6,external=0,history=history,replay="consumed",retained="MUTE",
                           revision=[5,6],separate="ASK"),"previous releases")
    check(m["crashes"]==[["review_staged",87,True,history],["review_committed",88,False,history]],
          "queue review crash")
    check(m["refusals"]==["wrong","spent","cancel","approve","context","time","text","voice","revision",
                            "session","superseded","invalidated","second","already_applied","world_version",
                            "world_content","wrong_scope","wrong_owner","missing_event","missing_receipt",
                            "changed_receipt","another_unknown","different_skill","different_ticket"],
          "queue review guards")
    for mode in ("source","exe"):
        check(read(E/(mode+".json"))["queue_review"]==dict(
              dialog=[[False,True,True,False],[False,True,True,True]],operation="CANCEL_REMINDER",
              transition=history,restart_notice=True,replay="consumed",items=["проверить почту","чай"],external=0),
              "owner review in "+mode)
    print("queue review: 24 refusals, 2 process exits, prior profile, Qt in source and EXE")


def migration():
    m = read(E/"migration.json")
    check(m["revision"]=="069cee293c37faeda4fa42c37f3ef8ba0aa9b9ba" and m["writer"]==
          "9b12c0355c116524b796ae74d22d9a5f3cd53ff12b73ff653926d8c73e371f39","historical writer")
    check(m["input_count"]==6 and m["excluded"]==["срок прошёл","за пределами 30 дней","больше 120 знаков","повтор"]
          and m["items"]==[[600,"открой блокнот"],[1801,"Проверить 📝"]] and m["limit"]==256 and
          m["acknowledged"]==1 and m["external"]==m["redelivered"]==0 and m["source_same"] is True,
          "migration data")
    check(m["settings"]==["edge",140,83,"large","Микрофон стенда",1,192000] and m["permissions"] is False and m["concurrent"]==[0,17]
          and m["cuts"]==[["archive",85,False],["row",85,False],["before",85,False],["after",85,True]],"interrupted copy")
    check(m["denied"]==["path"]*5+["corrupt","oversize","duplicate","boolean","fields","hardlink","repeat_id",
          "infinite","type","control","changed","elapsed","changed_during","published"],"copy refusals")
    check(m["chat"]==dict(writer="2e77e2a3ffa10aa3c18b6c8852422437ac4b58aba9fcdb0dbfe5514de273cab2",
          dialogs=[2,2,0],public_same=True,trace_copied=False,corrupt_isolated=True,
          states=["missing","proved","cancelled","technical_error"],
          denied=["-wal","-shm","-journal","truncated","extra","view","trigger","link","version","mismatch",
                  "state","proof","empty","changed"]),"chat migration")
    for mode in ("source","exe"):
        check(read(E/(mode+".json"))["migration"]==dict(archive=["missing","proved",2,0],
            dialog=[[False,True,True,False],[False,True,True,True]],created=2,excluded=1,seconds=[600,3601],
            voice="pavel",external=0,active_unchanged=True,source_unchanged=True),"migration dialog")
    print("0.8.9 migration 2 / 6, four explicit exclusions, four process exits, 19 refusals, 3 archived chats, 14 chat refusals")


def copies():
    report = read(E/"experience.json")
    trials = report["copy"]
    check(trials["base"]=="e2543287909239b3bb32838c970d8950cc0a519d","copy base")
    old,rows = trials["previous"],trials["current"]
    cases = ["pulse","cancel","disable","close","late","conflict","deadline","remove"]
    check(old["case"]=="pulse" and [r["case"] for r in rows]==cases,"copy cases")
    check(old["bytes"]>64*1024**2 and old["bytes"]==rows[0]["bytes"]==rows[1]["bytes"] and
          old["sha256"]==rows[0]["sha256"]==rows[1]["sha256"],"paired copy")
    for r in [old,*rows]:
        case = r["case"]
        state = ("FAILED" if case in ("cancel","disable","close") else "UNKNOWN"
                 if case in ("conflict","deadline","remove") else "SUCCEEDED")
        check(r["state"]==state and r["success"]==(state=="SUCCEEDED") and r["partial"]==0 and
              r["timer"] and r["replay"]=="consumed" and r["destination"]==(case in ("pulse","late","conflict"))
              and re.fullmatch("[a-f0-9]{64}",r["sha256"]),"copy receipt")
        check(r["calls"]==[[r is old,r is not old]] and r["before_publish"]==(r is not old) and
              r["initial"]==("SUCCEEDED" if r is old else "WAITING"),"copy order")
        ns = r["ns"]
        check(0<ns["dispatch"]<ns["qt"] and
              (0<ns["stop"]<ns["settled"] if case=="cancel" else ns["stop"] is ns["settled"] is None),"copy observations")
    for path in ["source.json","exe.json"]:
        data = read(E/path)
        check(data["export"]==dict(initial="WAITING",before_poll="ARMED",state="SUCCEEDED",replay="DENIED",
              sha256=report["recording"]["export_sha"],ms=data["containers"]["tone.m4a"]["ms"]),"Qt export")
    print("Qt copy before and after, 8 cases, source and EXE receipts")


def example_checks():
    report = read(E/"experience.json")["examples"]
    check(report["base"]=="2282dd5c90533a34197edb5ecef5f2bf46940129","example comparison")
    journal = [["START_LEARNING","SUCCEEDED"]]
    entry = ["accept","START_LEARNING"]
    mic = "один голосовой ввод"
    capture = [mic,"Сохранить этот голосовой пример"]
    dialogs = entry+capture+[mic]+capture+["Удалить","Удалить пример"]*2+capture+[
        "В личные фразы","Перенести пример"]*2
    check(report["previous"]==dict(page=2,dialogs=entry,inputs=[],after=[],journal=journal,occupied=True)
          and report["current"]==dict(page=2,dialogs=dialogs,inputs=[[False,False]]*3,after=["DENIED","ANSWER"],
                                     journal=journal,occupied=True),"example dialogs")
    prefix = ["AWAIT_PHRASE","CONFIRM_REQUIRED"]
    accept = prefix+["EXAMPLE_CONFIRMED_CANDIDATE_ONLY"]
    check(report["legacy"]==dict(events=prefix+["CANCELLED"]+accept+["SAVED"]+accept+["ALREADY_RECORDED"],
          text="доброе утро",label="GREET",source="VOICE_LEARNING_USER_CONFIRMATION_CANDIDATE"),"old candidate")
    guards = report["guards"]
    pairs = guards["denied"]
    by_code = {}
    for case,code in pairs:
        by_code.setdefault(code,[]).append(case)
    check(len(pairs)==40 and by_code=={
        "reserved_phrase":["built_in","search","active conflict"],
        "example_invalid":["corpus_only","command","capture","no","yes","wake","negation","choice"],
        "discard":["newline","too_long","empty","partial","conflict","timeout","session","device","generation",
                   "context","ordinary","cancel","stop","wrong purpose"],
        "stale":["decline","switch","disable","spoken yes","speech as approval","repeat withdrawal"],
        "changed":["expired","use timeout"],"example_busy":["disabled input"],"example_duplicate":["duplicate"],
        "example_changed":["label","source","unknown","different context"],"example_receipt":["changed"]}
        and guards["external"]==0 and guards["retained"]=="TIMER_STATUS"
        and guards["race"]==["DENIED"]*5+["QUEUED"],"example guards")
    check(report["crashes"]==[["between",81,1,"DENIED",False],["committed",82,0,"ANSWER",True]],"activation cuts")
    for filename in ("source.json","exe.json"):
        example = read(E/filename)["example"]
        wav = example["wav"]
        check(example==dict(text=["скайнет режим обучения","доброе утро"],wav=wav,
                            decisions=["START_LEARNING",mic,"«доброе утро» → Приветствие"],
                            queue="inactive",reopened=True,model=False,replay="DENIED",active="GREET",
                            after="DENIED",journal=journal) and len(wav)==len(set(wav))==2
              and all(re.fullmatch("[a-f0-9]{64}",v) for v in wav),"synthetic greeting")
    print("0.8.9, build32 and current teaching, 40 denials, one of six writers, two cuts, source and EXE")


def snapshots():
    d = read(E/"experience.json")["snapshots"]
    rows = [["revoke","stale"],["expire","changed"]]+[[label,"stale_target"] for label in
            ("replace","disconnect","locked","session","window","conflict")]
    check(d==dict(base="5a826f4689c841ea0693785ca1ca614293d30946",prior_substitution=True,
                  invalid=["none","no-primary","duplicate","overlap","size"],rows=rows,
                  success=["SUCCEEDED"]*3,acquisitions=[2,1],substitution="UNKNOWN",restart=[False,"UNKNOWN"]),
          "snapshot scopes and substitutions")
    additional = read(E/"snapshots.json")
    check(additional==dict(snapshots=d,faults=[["blank","blank_capture"],["revoke","screens_disabled"],
          ["collision","capture"],["lock","console_locked"],["corrupt","mismatch"],
          ["hardlink","image_write"],["replace","mismatch"]]),"snapshot changes during and after capture")
    for run in ("source","exe"):
        report = read(E/(run+".json"))["snapshot"]
        check(report==dict(previews=dict(primary=[3440,1440,1],all=[3440,1440,1]),
                           synthetic=[128,64],cancelled=2),"stand display and synthetic GDI")
    print("3 synthetic PNG receipts, 8 stale or cancelled, swapped PNG unresolved, 2 previews per build")


def recycle():
    d = read(E/"recycle.json")
    check(d==read(E/"experience.json")["recycle"] and
          d["base"]=="4081ba7cada36537c063ec8fce3bed848813816a" and d["prior"]==["substitute",-1,True]
          and d["staged_only"]==2 and d["unchanged"]==3,"recycle fixtures")
    refusals = dict(disabled="bin_disabled",empty="bin_empty",missing="recycle_bin",limit="bin_limit",
                    change="stale_target",locked="stale_target",revoke="stale_target",cancel="stale",
                    expiry="changed",qt_no="stale")
    rows = [[k,"DENIED",v,0,0,0 if k=="empty" else 2] for k,v in refusals.items()]
    rows += [[k,"FAILED","bin_not_sent",n,0,2] for k,n in
             (("stage_error",1),("during",2),("late_clock",2),("withdraw",2))]
    remaining = dict(arrival=1,partial=1,aborted=0,abort_unknown=0,error=0,foreign=2,timeout=2,
                     repeat=2,unexpected=1,post_error=1,no_receipt=0,recycled=1,lost=0,late=1)
    rows += [[k,"UNKNOWN","verifier_exception" if k in {"lost","late"} else "verification_not_accepted",
              2,1,n] for k,n in remaining.items()]
    rows += [[k,"SUCCEEDED","verified",2,1,0] for k in ("voice","order")]
    rows.append(["exception","UNKNOWN","executor_exception",2,1,2])
    check(d["rows"]==rows and d["journal"]==["FAILED"]*4+["REVIEWED"]*14+["SUCCEEDED"]*2+["UNKNOWN"],
          "recycle scope, receipts and restart")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["recycle"]==dict(default="bin_disabled",children=2,parent_refused=True,
              staged=0),"two fixture items, no recycle access")
    print("synthetic bin: 10 refusals, 4 staged failures, 15 holds, 2 complete, no real bin")


def capture_start(report):
    check(report["base"]=="e412bb0b50f2a0afeacb578f1f01c08165cfc55a","start baseline")
    prior = report["before"]
    check(prior["case"]=="prior" and prior["initial"]=="SUCCEEDED" and prior["calls"]==[True]
          and prior["journal"]==["SUCCEEDED"] and prior["decoded"] and prior["closed"]
          and prior["replay"]=="DENIED" and prior["signal"][0]>=prior["elapsed"]>=600,"previous start")
    cases = ("delay","screen","stop","cancel","context","disable","expired","change","binding","occupied",
             "access","lost","denied","early","invalid","hang","button","drop","exit","close","replace",
             "died","late","retire","ready-cancel","revoke","active-close","race")
    check([row["case"] for row in report["after"]]==list(cases),"start trials")
    for row in report["after"]:
        name = row["case"]
        decoded = name in ("delay","screen","stop","revoke","race")
        check(row["race"]==(dict(permission=False,running=False) if name=="race" else None),"revocation")
        dispatched = name not in cases[3:12]
        status = "SUCCEEDED" if decoded or name=="active-close" else (
            "UNKNOWN" if dispatched or name=="lost" else "FAILED")
        journal = [status,"FAILED"] if name=="race" else [status]*(2 if name=="stop" else 1)
        check(row["initial"]=="WAITING" and row["replay"]=="DENIED" and row["closed"] is True and
              row["calls"]==([False] if dispatched else []) and row["claimed"]==dispatched and
              row["journal"]==journal and row["decoded"]==decoded and
              row["timer"]==(name=="delay"),"capture "+name)
    now = report["after"][0]
    check(0<=now["elapsed"]<=now["signal"][0]<600,"timer while pending")
    for path in ["source.json","exe.json"]:
        check(read(E/path)["capture_start"]==dict(initial="WAITING",before_poll="ARMED",
              state="SUCCEEDED",replay="DENIED"),"capture pipe")
    print("Capture start: 28 trials. Signal ms",prior["signal"][0],"->",now["signal"][0])


def capture_end(rows):
    modes = ["delay","prior","error","replace","expired","cancel","late","owner","exit","overlap"]
    check([row["mode"] for row in rows]==modes,"stop trials")
    for mode,row in zip(modes,rows):
        active = mode!="prior"
        skipped = mode in ("expired","cancel")
        ok = mode in ("delay","exit","overlap")
        state = "SUCCEEDED" if ok else "FAILED" if skipped else "UNKNOWN"
        journal = [["WEATHER","SUCCEEDED"]] if mode=="overlap" else []
        if active:
            journal.append(["STOP_RECORDING",state])
        check(row["alive"]==active and row["journal"]==journal and row["decoded"]==ok and
              row["result"]==("WAITING" if active else "DENIED") and row["replay"]=="DENIED" and
              row["claimed"]==(active and not skipped) and row["locked"]==(ok or mode in ("late","owner"))
              and row["timer"]==(mode=="delay") and row["signal"][1]==active and
              row["elapsed"]<=row["signal"][0],"stop "+mode)
    for path in ["source.json","exe.json"]:
        data = read(E/path)
        check(data["capture_end"]==dict(initial="WAITING",before_poll="ARMED",state="SUCCEEDED",
              replay="DENIED",sha256=data["export"]["sha256"]),"Qt stop")
    print("Capture end: 10 fixture trials, source and EXE control byte + media verification")


def finalization(rows):
    check(len(rows)==2,"fixture shutdown")
    for row,mode in zip(rows,("delay","prior")):
        check(row["mode"]==mode and row["alive"]==(mode=="delay") and
              row["result"]=="SUCCEEDED" and row["replay"]=="DENIED" and row["decoded"] is True and
              row["journal"]==[["STOP_RECORDING","SUCCEEDED"]] and row["early"]==0 and
              row["signal"]>=row["elapsed"]>=(600 if mode=="delay" else 0),"stop recording characterization")
    print("Historical build43: STOP_RECORDING accepted an already exited process. Delayed signal ms",rows[0]["signal"])


def launch_wait(report):
    check(report["base"]=="bc4e298f6190310fbbde50bca24f0f08fefee344","launch baseline")
    before,rows = report["before"],report["after"]
    check(len(before)==3 and len(rows)==25,"launch cases")
    ask = ["ASK","windows"]
    success = ["SUCCEEDED","verified"]
    for i,(case,minimum) in enumerate([("immediate",250),("delayed",850),("missing",7000)]):
        ok = i!=2
        old,now = before[i],rows[i]
        check(old[:3]==[case,ok,0] and minimum<=old[3]<=old[4],"previous wait")
        outcome = success if ok else ["UNKNOWN","verification_not_accepted"]
        check(now[:5]==[case,1,[outcome[0]],[ask,outcome],ok] and now[5]>=minimum and 0<now[6]<now[5],
              "responsive launch")
    expected = [["prepare-"+name,0,[],[["DENIED","launch_cancelled" if name in ("cancel","selection")
                else "stale_target"]],False] for name in ("cancel","expire","replace","selection")]
    expected += [["ready-"+name,0,["FAILED"],[ask,["FAILED","launch_not_sent"]],False] for name in
                 ("cancel","close","window","expire","selection","binding","context","disable","revoke")]
    expected += [[name,1,["SUCCEEDED"],[ask,success],name.startswith("ready-")] for name in
                 ("ready-overlap","ready-voice","ready-alias","sent-late","sent-context")]
    expected += [["verify-"+name,1,["UNKNOWN"],[ask,["UNKNOWN",code]],False]
                 for name,code in (("gone","launch_interrupted"),("swap","verification_not_accepted"))]
    expected += [["ready-retire",0,["UNKNOWN"],[],False],["sent-retire",1,["UNKNOWN"],[],False]]
    check(rows[3:]==expected,"launch authority and retirement")
    for run in ("source","exe"):
        check(read(E/(run+".json"))["launch_worker"]==["initialized","taskmgr","cancelled before approval"],
              "task manager preview only")
    print("Qt launch, 25 controlled trials, 2 retirements. Signal ms", [r[4] for r in before],
          "->",[r[6] for r in rows[:3]])


def runtime():
    short = read(E/"launch-short.json")
    check(short["build"]=="build42b" and short["zip"]=="72c3c8daa908b167c8fab126b4248a9f879932a874c737e45a0050dcd04c698b" and
          short["launch_wait"]["after"][2]==["missing",1,["UNKNOWN"],[["ASK","windows"],
            ["UNKNOWN","verification_not_accepted"]],False,6995,29],"excluded launch measurement")
    prior = read(E/"launch-prior-short.json")
    check(prior["build"]=="build43" and prior["zip"]=="5fe90661c40473c5c79825457e7d5238f51bb1284b8ecca529e52ccd1cfa1dc5" and
          prior["launch_wait"]["before"][2]==["missing",False,0,6989,6989] and
          prior["launch_wait"]["after"][2]==["missing",1,["UNKNOWN"],[["ASK","windows"],
              ["UNKNOWN","verification_not_accepted"]],False,7062,22],"excluded prior measurement")
    launch_wait(read(E/"experience.json")["launch_wait"])
    launch_wait(read(E/"launch-repeat.json"))
    recycle()
    snapshots()
    player_wait()
    silent_player()
    console_checks()
    example_checks()
    copies()
    disputes()
    replay()
    migration()
    repair()
    alternatives()
    addresses()
    personal()
    turns()
    outputs()
    applications()
    playback()
    focus_checks()
    owners()
    targets()
    destinations()
    speech()
    interruptions()
    finalization(read(E/"finalization.json"))
    capture_end(read(E/"capture-end.json"))
    capture_start(read(E/"capture-start.json"))
    overlap()
    receipts()
    agenda()
    revision()
    scope()
    check(sha(E/"runtime.json.gz")==sha(ROOT/"docs/foundation/evidence/run-1.json.gz"),"A trace")
    local = read(E/"latency.json")
    rows = local["ns"]
    check(local["phrase"]=="привет" and local["columns"]==["replay","text","reviewed_transcript"] and
          len(rows)==120 and all(len(r)==3 and all(type(t) is int and t>0 for t in r) for r in rows),
          "greeting timing")
    print("greeting p95 ms",*[sorted(group)[113]/1e6 for group in zip(*rows)])
    parallel = read(E/"text-ns-concurrent.json")
    check(len(parallel)==120 and all(type(n) is int and n>0 for n in parallel),"concurrent timing")
    check(read(E/"preview.json")==dict(model="small",rows=[read(E/"speech.json")["preview"]]*5),
          "isolated preview series")
    print("A concurrent p95 ms",sorted(parallel)[113]/1e6,"five isolated synthetic previews")
    times = read(E/"text-ns.json")
    check(len(times)==120 and min(times)>0,"latency")
    test = read(E/"contracts.json.gz")
    clock = read(E/"clock.json.gz")
    check(test["guards"]==clock["guards"] and clock["matrix"]==test["matrix"],"clock repeat")
    guard = test["guards"]
    check(guard["injected_false_success_guard"]==["DENIED"]*15+["UNKNOWN"] and
          guard["recovered"]==["UNKNOWN","REVIEWED","UNKNOWN"] and len(guard)==17,"guards")
    check(["clock",2] in clock["application"] and test["application"]==test["offline"]==clock["offline"],"clock")
    for origin in ("source","exe"):
        d = read(E/(origin+".json"))
        check((d["classes"],d["settings"],d["timer"],d["chat"])==(51,97,1,["missing","proved"]),"probe")
        check([i for i,t,b in d["wav"] if b]==[0,2,4,6,7] and len(d["wav"])==10,"audio")
        check(d["clarify"]==["ASK","SUCCEEDED"] and
              [(k,b) for k,b,n in d["roundtrip"] if n>44]==[("SET_TIMER",True),("CANCEL_TIMER",False)],"voice")
        check(d["devices"] and d["audio_output"] and min(d["synthesis"].values())>44,"devices")
        check(set(d["synthesis"])=={"irina","pavel","ruslan"},"local synthesis")
        for voice in d["synthesis"]:
            sample = d["waveforms"][voice]
            check(pcm_stats(sample,22050 if voice=="ruslan" else 16000) and
                  d["synthesis"][voice]>=sample["frames"]*2+44,"speech signal")
        media_report(d["containers"])
        queue = d["spoken_list"]
        check(queue["lines"]==256 and queue["chars"]==5387 and pcm_stats(queue["wave"],16000) and
              queue["summary"]=="Всего напоминаний — 256. Первое в списке на 1 января в 09:15:00. проверить почту",
              "spoken list")
        states = [row[2] for row in d["dialogue"]]
        check(states==["WAKE","review","review","IGNORED","IGNORED","review",
                       "IGNORED","review","IGNORED","review","DRAFT","review"],"dialogue")
        check([i for i,t,s,stop in d["dialogue"] if stop]==[2,10] and 59<=d["followup_seconds"]<=60,
              "stop or wake")
        greeting,timer = d["lessons"]
        check(greeting==["доброе утро","доброе утро","GREET","LEARNED","доброе утро","ANSWER",0,"DENIED"]
              and timer[:6]==["пора заваривать чай","пора заваривать чай","180","LEARNED",
                               "пора заваривать чай","ASK"] and 179<=timer[6]<=180
              and timer[7]=="DENIED","voice lessons")
        ambient = d["standby"]
        trials = ambient["trials"]
        check([t["order"] for t in trials]==[[6,8,1],[4,6,0],[6,3],[6,4],[8,9]] and
              [t["state"] for t in trials]==["review","WAKE","IGNORED","IGNORED","review"]
              and all(t["samples"]>13*16000 and t["elapsed_ms"]>0 for t in trials),"long idle")
        check([t["text"] for t in trials]==[d["dialogue"][i][1] if i is not None else ""
              for i in [1,0,3,None,9]] and all(0<t["span_ms"]<=9000 for t in trials if t["text"]),
              "continuous endpoints")
        check(ambient["stop"]=="скайнет замолчи" and set(ambient["phrase"])=={"irina","pavel"}
              and min(ambient["phrase"].values())>1600,"stop and phrase")
    paired = read(E/"cadence.json")
    expected = {1:"поставь таймер на одну минуту",3:None,5:"громкость сорок два процента",
                7:"открой блокнот",8:None,9:"напомни через минуту проверить чай"}
    check([(r["i"],r["phase_ms"],r["expected"]) for r in paired]==
          [(i,ms,t) for i,t in expected.items() for ms in range(0,5400,900)]
          and len({r["pcm"] for r in paired})==36,"paired design")
    for mode,hits in (("bounded",13),("continuous",24)):
        check(all((r[mode][-1][2]=="review")==bool(r[mode][-1][3]) and
                  all(e[2]!="review" and not e[3] for e in r[mode][:-1]) for r in paired),"first review")
        check(sum(r[mode][-1][3]==r["expected"] for r in paired if r["expected"])==hits
              and not any(r[mode][-1][3] for r in paired if not r["expected"]),"paired outcome")
    check([(r["i"],r["phase_ms"],r["bounded"][-1][3]) for r in paired if r["bounded"][-1][3]
           and r["expected"]!=r["bounded"][-1][3]]==[(5,2700,"громкость сорок два")],"truncation")
    flow = read(E/"experience.json")
    narration = flow["narration"]
    [delivery] = narration["delivery"]
    check(narration["count"]==narration["lines"]==20 and pcm_stats(delivery["wave"],16000) and
          delivery["text"]=="Всего напоминаний — 20. Первое в списке на 1 января в 09:01:00. проверить почту"
          and narration["negative"]==[["silent","silent_speech"],["stereo","pcm"],["short","truncated_speech"]],
          "Qt narration")
    check(flow["standby"]==dict(blocked=["cancel","new context","device","target","echo","stale","long",
          "unaddressed","overlap"],choices=[["Отмена",False,"Отмена"],["Исправить",True,"Отмена"],
          ["Принять",True,"Отмена"]],external=0),"standby guards")
    check(flow["alerts"][:2]==["listening","released"] and [t for t,n in flow["alerts"][2:] if n>44]
          ==["чай","кофе"],"release before speech")
    check(flow["delivery"]==[["чай","кофе"],["кофе"],[]],"queue after restart")
    check(flow["interaction"]==dict(context=True,draft="громче",expired=True,external=0,reset=True),"draft")
    check(sum(r[1]=="DENIED" for r in flow["temporal"])==11 and not flow["recording"]["capture"]
          and not flow["recording"]["outside"] and not flow["recording"]["overwrite"],"experience")
    capture_checks(flow["recording"])
    export_checks(flow["exports"])
    mentions = flow["recording"]["mentions"]
    check(flow["recording"]["revoked"] and len(mentions)==105 and mentions.count("DENIED")==103
          and mentions.count("ANSWER")==2,"capture controls")
    indirect = flow["indirect"]
    check(indirect["prefixes"]==["не ","пример ","он сказал ","если будет время "] and
          indirect["rows"]==[[r[0],r[1]]+["DENY"]*4 for r in test["matrix"] if r[4]!="DENY"],"prefixes")
    lesson = flow["lessons"]
    check(len(lesson["refused"])==17 and all(row[2] in ("reserved_phrase","invalid_lesson","already_bound")
          for row in lesson["refused"]) and lesson["activation"]==1 and
          all(lesson[key] for key in ("stale","context","conflict","corruption","disabled")) and
          lesson["revived"]==lesson["unexpected"]==0,"personal phrases")
    expressions = flow["expressions"]
    check([r[1] for r in expressions]==["WEATHER","WEATHER","MUSIC_PREV","VOLUME_UP","VOLUME_DOWN",
          "PRESS_TAB","DICTATION_MODE_OFF","SYSTEM_STATUS"]+["DENY"]*9 and
          [r[2] for r in expressions[:2]]==["минске","санкт-петербурге"],"language scope")
    cycle = read(E/"cycle.json")
    check([r["lesson"] for r in cycle["rows"]]==["LEARNED","GREET"],"phrase after restart")
    check(cycle["process_exit"]==0 and cycle["history"]==[
        ["RESTART_SKYNETVS","SUBMITTED"],["EXIT_SKYNETVS","SUBMITTED"]],"lifecycle")
    check([r["previous"] for r in cycle["rows"]]==[[],cycle["history"][:1]]
          and all(r["speed"]==103 and not r["visible"] for r in cycle["rows"]),"successor")
    ui = read(E/"ui.json")
    check(ui["STOP_LISTEN"]=="no_listener" and ui["STOP_TALKING"]=="no_playback","idle refusals")
    check(ui["phrase"]=="GREET" and ui["privileges_reset"] and ui["restored_speed"]==96 and ui["lifecycle_cancelled"]
          and ui["tamper_rejected"]==["key","archive","signature"],"Qt")
    print("A p95 ms",sorted(times)[113]/1e6,"Qt, clock, voice, chat and recovery checked")


def editor_child():
    r = read(E/"live/editor-child.json")
    check(r["complete"] is True and r["exit"]==0 and r["destroyed"]==[True]*3 and r["qt_closed"]
          and r["source"]==sha(ROOT/"verification/editor_fixture.cpp")
          and r["driver"]==sha(ROOT/"verification/editor_external.py")
          and re.fullmatch("[0-9a-f]{64}",r["binary"]),"child editor and cleanup")
    check(r["denials"]==[["ambiguous","select_single_edit"]]+
          [["cancel","stale"],["selection","stale_target"],["field ABA","stale"]]*2 and
          r["duplicates"]==26,"child editor refusals")
    expected = []
    fields = [["",0,0],["",0,0]]
    for i,ending in enumerate(("\r\n","\r")):
        line = "Добрый день,"
        new = line+ending
        final = "выключи диктовку"
        for phrase,kind,skill,content in (
            ("включи диктовку","text","DICTATION_MODE_ON",""),
            ("Добрый","final","APPEND_DRAFT","Добрый"),
            ("день","final","APPEND_DRAFT","Добрый день"),
            (",","text","APPEND_DRAFT",line),
            ("новая строка","text","PRESS_ENTER",new),
            ("нажми таб","text","PRESS_TAB",new+"\t"),
            ("🙂","text","APPEND_DRAFT",new+"\t🙂"),
            ("сотри последний символ","text","PRESS_BACKSPACE",new+"\t"),
            ("удали символ","text","PRESS_BACKSPACE",new),
            ("удали символ","text","PRESS_BACKSPACE",line),
            ("открой блокнот","final","APPEND_DRAFT",line+" открой блокнот"),
            ("буквально выключи диктовку","text","APPEND_DRAFT",final),
            ("выйди из режима диктовки","final","DICTATION_MODE_OFF",final)):
            end = len(content.encode("utf-16-le"))//2
            fields[i] = [content,end,end]
            expected.append([i,phrase,kind,skill,"SUCCEEDED",fields.copy()])
    check(r["rows"]==expected and r["journal"]==[row[3:5] for row in expected],"child text and cursor")
    print("Win32 child: 22 edits, 4 mode transitions, 26 repeats refused, 7 denials, all closed")


def routes():
    # Offline only. A and B label the two outputs, C the separate communications role.
    p = E/"live/routes-49.json"
    d = read(p)
    check(sha(p)=="ecf2c82df0857ad1758a3e0264d50d8318961cc9a6cfe1cbdd8496c1440e1d7e"
          and d["driver"]==sha(ROOT/"verification/routes_live.py")
          and d["runner"]==sha(ROOT/"verification/volume_trials.py")
          and d["zip"]=="69beccea1dcce47983d914bca2f0516d7d36cb27791a7322f8ea9665258b5c78"
          and d["restored"] is True and d["elapsed_ms"]==6911,"physical routes")
    check([text for _,text in d["inputs"]]==["звук в наушники","звук на колонки"]+["переключи звук"]*2
          and len(set(k for k,_ in d["inputs"]))==3 and d["inputs"][2]==d["inputs"][3],"routing speech")
    steps = ["AUDIO_OUTPUT_"+kind for kind in ("HEADPHONES","SPEAKERS","TOGGLE","TOGGLE")]
    states = ["AAC","BBC","AAC","BBC","AAC"]
    check(d["rows"]==[dict(skill=skill,before=states[i],planned=states[i+1],after=states[i+1],
                           status="SUCCEEDED",code="verified",verified="VERIFIED",repeat="stale")
                      for i,skill in enumerate(steps)] and
          d["journal"]==[[skill,"SUCCEEDED"] for skill in steps],"endpoint transitions and receipts")
    print("Windows: 4 verified route changes, communications untouched, restored, no live replay")


def acoustics():
    p = E/"acoustics.json"
    d = read(p)
    check(sha(p)=="8191320c79e0350486e1cfe2a11c00ad8d91e46b49a051e02e7d9d592749328a","paired audio")
    forms = d["grammar"][:16]
    check(forms==["ввод","энтер","новая строка","перенос строки","нажми энтер","таб","нажми таб",
                  "вставь таб","вставь табуляцию","удали символ","сотри последний символ",
                  "выключи диктовку","выключи режим диктовки","заверши диктовку",
                  "останови диктовку","прекрати печать"],"command set")
    # Operation labels independent of the Desktop parser, restricted to these recorded outputs.
    labels = dict(zip(forms,"EEEEE"+"TTTT"+"DD"+"XXXXX",strict=True))
    rows = d["rows"]
    check(len(rows)==128==len({r["wav"] for r in rows}) and
          all(re.fullmatch("[a-f0-9]{64}",r["wav"]) for r in rows),"distinct samples")
    words = [r["word"] for r in rows]
    check(words[:32]==words[32:64] and words[64:96]==words[96:] and
          len(set(words))==48 and words[:16]==words[64:80]==forms,"controls and challenge")
    for i,r in enumerate(rows):
        check((r["voice"],r["speed"])==[("irina",100),("pavel",100),("irina",85),("pavel",115)][i//32]
              and r["reference"]==("irina" if i//32%2 else "pavel"),"reference speaker")
        scores = r["scores"]
        check(list(scores)==forms and all(0<=v<=2 for v in scores.values()),"distances")
        w = min(scores,key=scores.get)
        other = min(scores[x] for x in forms if labels[x]!=labels[w])
        candidate = w if labels.get(r["limited"])==labels[w] and scores[w]<=.85*other else ""
        check(w==r["winner"] and r["hint"]==candidate,"acoustic proposal")
    for group,expected,n in [(rows[:64],[(14,0,0),(30,0,16),(30,2,32),(16,0,1)],25),
                             (rows[64:],[(12,0,0),(29,0,16),(29,3,32),(17,0,4)],18)]:
        results = []
        for field in ("raw","limited","winner","hint"):
            pairs = [(labels.get(r["word"]),labels.get(r[field])) for r in group]
            results.append((sum(x==y and x is not None for x,y in pairs),
                            sum(x!=y and x is not None and y is not None for x,y in pairs),
                            sum(x is None and y is not None for x,y in pairs)))
        check(results==expected and sum(r["word"] not in labels and r["word"]==r["raw"]
                                        for r in group)==n,"operation versus verbatim")
        print("32 commands + 32 controls (correct, wrong operation, false command)",results,"verbatim",n)


def live():
    routes()
    editor_child()
    def get(file):
        return read(E/"live"/(file+".json"))
    # Only build19 made this one approved request. Keep all six original source hashes.
    check(sha(E/"live/public-ip.json")=="1014352b4cf876a0fee5e0d7ffb2f5b7a2d30aba5ecb3cc680d3ea7eae7bf9d6",
          "historical IP observation")
    sources = get("public-ip")["sources"]
    check(get("public-ip")==dict(site="api.ipify.org",scope="public",method="GET",verified=True,
          requests=1,http=[200],outcome="SUCCEEDED",code="verified",spoken_address=False,
          in_database=False,sources=sources),"one live public IPv4 check")
    voice = get("voice-live")
    check(voice["decoder_completed"] and voice["played"] and voice["samples"]==51200
          and 0<voice["seconds"]<=5,"voice")
    rows = get("b16-live2")
    check(all(r["status"]=="SUCCEEDED" for r in rows) and rows[-1]["exists"] is False
          and rows[-2]["dimensions"]==[420,120] and rows[4]["readback"]=="Проверка\r\n","window")
    check(get("b16-music1")[-2][1]=="UNKNOWN" and get("restored")=={"paused":True,"restored":True},"volume")
    check([(r[0],r[1],r[4],r[5]) for r in get("player")]==[
        ("MUSIC_"+k,"SUCCEEDED",s,b) for k,s,b in (("PLAY","Playing",False),("NEXT","Playing",True),
        ("PREV","Playing",True),("PAUSE","Paused",False))],"music")
    check([get("desk-bapp"+str(i)+"--allow-one-editor")[0]["status"] for i in (1,2)]==
          ["UNKNOWN","SUCCEEDED"],"editor")
    check([r["status"] for r in get("desk-bapp2--allow-folder-sound-taskmgr")]==
          ["SUCCEEDED","SUBMITTED","UNKNOWN"],"system")
    check([r[2] for r in get("web")]==["SUBMITTED"]*3+["SUCCEEDED"],"web")
    screen = get("screen")
    check(screen["helper"]==read(ROOT/"src/skynet/resources.json")["recorder"]["sha256"]
          and not screen["mic"] and not screen["loopback"] and screen["indicator"]
          and screen["temporary_video_removed"] and screen["window_closed"],"video conditions")
    check(screen["events"]==[[skill,"SUCCEEDED","verified"]
          for skill in ("START_SCREEN_RECORDING","STOP_RECORDING")],"video trace")
    media = screen["media"]
    check(media["audio_streams"]==0 and media["decoded"]==2 and media["codec"]=="H264"
          and media["nonuniform"] and 2<media["span_s"]<5 and min(media["width"],media["height"])>0,"video")
    audio = get("loopback")
    check(audio["helper"]==screen["helper"] and not audio["screen"] and not audio["mic"]
          and audio["loopback"] and audio["indicator"] and audio["temporary_audio_removed"]
          and audio["window_closed"] and 1000<audio["elapsed_ms"]<=4000 and audio["bytes"]>0,
          "loopback conditions")
    check(audio["events"]==[[skill,"SUCCEEDED","verified"]
          for skill in ("START_AUDIO_RECORDING","STOP_RECORDING")],"audio trace")
    stream = audio["media"]
    check((stream["codec"],stream["channels"],stream["tracks"],stream["hz"])==("AAC",2,1,48000)
          and 1<stream["pcm_frames"]/stream["hz"]<=4,"audio decode")
    # One authorized run in the source checkout. No audio retained in the evidence.
    latest = get("loopback-45")
    check(sha(E/"live/loopback-45.json")=="05b3bbcb1342e17122d6ed271da0067421685dceaa8ed8398ffb6c3ee2093430"
          and sha(ROOT/"verification/loopback_live.py")=="37ec2241607bfdcd29490cbf2593af2264d8e51760628bd767f6adfb8fb91560",
          "live capture evidence")
    check(latest["events"]==[[skill,"WAITING","ARMED","SUCCEEDED","DENIED"]
          for skill in ("START_AUDIO_RECORDING","STOP_RECORDING")] and latest["helper"]==audio["helper"]
          and not latest["forced"] and latest["indicator"] and latest["temporary_audio_removed"]
          and latest["window_closed"] and latest["loopback"] and not latest["mic"] and not latest["screen"]
          and 0<latest["bytes"] and 1000<latest["elapsed_ms"]<=4000 and
          latest["media"]==dict(codec="AAC",tracks=1,channels=2,hz=48000,pcm_frames=84992),"live start/stop")
    rejected = E/"rejected-45"
    change = read(rejected/"revoke.json")
    key = VerifyKey((rejected/"test.pub").read_bytes())
    old = json.loads(key.verify((rejected/"manifest.json").read_bytes(),(rejected/"manifest.sig").read_bytes()))
    check(sha(rejected/"test.pub")=="e43e6bdecec2c40987c53ffe0dbc29237c306212bea051835237965379a80cb4" and
          old["zip"]==change["zip"]=="be71d5d6ac2bde0c7ff367bdda0e09cd086e42059da0b50065b6cec4e56f5a3e" and
          change["case"]["race"]==dict(permission=False,running=True) and
          change["case"]["journal"]==["SUCCEEDED","FAILED"] and change["case"]["closed"],"rejected race")
    # history reconstructs the earlier source tree independently from the pinned commit.
    check(get("loopback-45-sources")=={"src/"+k:v for k,v in old["sources"].items()},
          "build45 live sources")
    print("Windows loopback from sources: 84992 PCM frames, both replays denied, deleted")
    # Historical selection check in hidden Edit controls, never foreground evidence.
    editor = get("editor")
    check(editor["closed"] and editor["reset"] and editor["window_info"]==["ANSWER"]*2,"editor lifetime")
    rows = editor["rows"]
    check(len(rows)==33 and all(r[4]=="SUCCEEDED" and 0<=r[6]<=r[7] for r in rows) and
          editor["journal"]==[[r[3],r[4]] for r in rows],"writes")
    check([k for k,code in editor["denials"]]==["no field","password","readonly","disabled"]+
          ["cancel","selection","target ABA","field changed","explicit deselection"]*2,"field guards")
    check([(v,t) for v,t,s,n in editor["wav"] if s==t and n>32000]==
          [("irina","доброе утро"),("pavel","сегодня хорошая погода")],"dictated waveforms")
    for i,(name,nl) in enumerate((("Edit","\r\n"),("RICHEDIT50W","\r"))):
        group = rows[16*i:16*i+16]
        check(all(r[0].lower()==name.lower() for r in group),"field")
        base = "Добрый день,"
        expected = ["","Добрый","Добрый день",base,base+nl,base+nl+"\t",base+nl+"\t🙂",
                    base+nl+"\t",base+nl,base,base+" открой блокнот","выключи диктовку",
                    editor["wav"][i][2],"выключи диктовку"]
        check([r[5] for r in group]==expected+expected[-1:]*2 and
              all(r[6]==r[7]==len(r[5].encode("utf-16-le"))//2 for r in group[:14]) and
              group[10][3]=="APPEND_DRAFT" and group[12][2]=="final" and
              group[14][3]=="DICTATION_MODE_OFF","text and offsets")
    mic = E/"live/mic-release-47.json"
    check(sha(mic)=="5cde230e4cfb0a17fa63e045bd8d82f0e4f5d367ce3fce6ee0d0b62bb6950435" and
          read(mic)==dict(live=True,zip="6a46130720ca97c36c4cde3d9ed57918855c110de93a88434770659a1ea38246",
              runner=sha(ROOT/"verification/mic_release_live.py"),openings=1,input_ms=390,
              discarded_blocks=4,recognition=False,output="test",closed=True,speech_continued=True,
              restarts=0,external=0,window_closed=True,process_ms=437),"microphone release")
    print("Windows input once, 390 ms, no recognition or speaker, closed without restarting")
    path = E/"live/levels-47.json"
    volume = read(path)
    check(sha(path)=="fa1f07820102f63b03cead6207856eb0e1faa42ab52386798987231b9ca4dbff"
          and volume["physical"] is True and volume["driver"]==sha(ROOT/"verification/volume_live.py")
          and volume["runner"]==sha(ROOT/"verification/volume_trials.py")
          and volume["zip"]=="6a46130720ca97c36c4cde3d9ed57918855c110de93a88434770659a1ea38246"
          and volume["cycle"]["inputs"]==read(E/"levels.json")["cycles"][0]["inputs"],"live volume identity")
    level_cycle(volume["cycle"],"irina",physical=True)
    print("Windows multimedia: six verified changes in 3652 ms, restored to 100%, source only")
    print("live records checked, no device tests repeated")


if __name__=="__main__":
    if sys.argv[1:]==["--seal"]:
        with INDEX.open("x",encoding="utf-8",newline="\n") as f:
            json.dump(inventory(),f,indent=2,sort_keys=True)
            f.write("\n")
    check(read(INDEX)==inventory(),"evidence inventory")
    lab_recheck()
    task_register((ROOT/"docs/project/backlog.md").read_text("utf8"))
    project_context()
    package()
    recovery()
    continuity()
    language()
    runtime()
    packaged_apps()
    levels()
    released_forms()
    dictation()
    i01_demo()
    frames()
    frames_v2()
    frames_v3()
    frames_transfer()
    frames_transfer_v2()
    cognitive_1()
    cognitive_2()
    cognitive_3()
    cl2_1()
    cl2_2()
    cl2_3()
    cl3_1()
    cl3_2()
    cl3_3()
    cl3_4()
    cl4_4()
    cl4_3()
    cl4_2()
    cl4_1()
    passage()
    acoustics()
    live()
    print("verified",sha(INDEX))
