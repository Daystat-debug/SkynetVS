import sys,subprocess
from pathlib import Path
from nacl.signing import SigningKey
root=Path(sys.argv[1]).resolve()
root.mkdir(parents=True,exist_ok=False)
repo=Path.cwd()
p=root/'host'
subprocess.run([sys.executable,'-B',repo/'docs/maintenance/desktop_install_fix/restore.py','lab',p],check=True)
key=SigningKey.generate()
(root/'fixture.secret').write_bytes(bytes(key))
file=p/'modules/desktop_release.py'
file.write_text(file.read_text().replace('0.6.2','0.6.3').replace('38742','41791').replace('dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97',key.verify_key.encode().hex()))
# Active 0.6.3 worker had the pre-fix window, manager is the installed fixed version.
old=subprocess.check_output(['git','-C',str(p),'show','HEAD~1:modules/desktop_window.py'])
(p/'modules/desktop_window.py').write_bytes(old)
subprocess.run(['git','-C',str(p),'commit','-am','Test-only isolated Lab verifier and 0.6.3 worker'],check=True)
