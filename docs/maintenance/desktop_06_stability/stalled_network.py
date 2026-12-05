"""An inert loopback proxy accepts a connection and produces no response."""
import os,sys,subprocess,threading,socket,time,json
from pathlib import Path
import psutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_06"))
from verify_installer import wait,desktop

def run(root,spy):
    profile=Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Profiles/lab"/root.name
    assert not profile.exists()
    exe=Path(os.environ["LOCALAPPDATA"])/"SkynetVS Desktop Lab/SkynetVS.exe"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));sock.listen()
        url="http://127.0.0.1:"+str(sock.getsockname()[1])
        env=dict(os.environ,WSS_PROXY=url,HTTPS_PROXY=url,TTS_VOICE="ru-RU-SvetlanaNeural",SKYNETVS_DIAGNOSTIC_SYNC="0")
        p=subprocess.Popen([exe,"--profile",profile,"--probe","gui"],env=env)
        worker=wait(lambda:next(iter(psutil.Process(p.pid).children()),None))
        window=desktop.window(worker)
        window.child_window(title="Готов к команде",control_type="Text").wait("visible",timeout=60)
        start=time.monotonic()
        desktop.submit(profile,1)
        sock.settimeout(20)
        connection,_=sock.accept()
        with connection:
            stack=subprocess.run([spy,"dump","--pid",str(worker.pid)],capture_output=True,timeout=12)
            (root/"network-stack-before.txt").write_bytes(stack.stdout+stack.stderr)
            now=time.monotonic()
            desktop.tray_menu(worker,"Выйти")
            exit_requested=time.monotonic()
            try:
                p.wait(42)
                timed_out=False
            except subprocess.TimeoutExpired:
                timed_out=True
                stack=subprocess.run([spy,"dump","--pid",str(worker.pid)],capture_output=True,timeout=12)
                (root/"network-stack-after.txt").write_bytes(stack.stdout+stack.stderr)
            measured=time.monotonic()-exit_requested
        try:p.wait(18)
        except subprocess.TimeoutExpired:
            assert worker.ppid()==p.pid and Path(worker.exe())==exe
            worker.terminate();worker.wait(5);p.wait(10)
        print(json.dumps(dict(accepted_after_s=round(now-start,3),exit_wait_s=round(measured,3),timed_out=timed_out)))
if __name__=="__main__":run(*(Path(x) for x in sys.argv[1:]))
