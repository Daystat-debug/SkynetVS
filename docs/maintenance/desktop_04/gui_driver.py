"""Reuse Desktop 0.3 acceptance with UIA invocation of the moving Windows overflow button."""
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_03"))
import verify_desktop as desktop


def tray_item():
    def find():
        icons=[]
        for cls in ("Shell_TrayWnd","TopLevelWindowForOverflowXamlIsland","NotifyIconOverflowWindow"):
            host=desktop.UI.window(class_name=cls)
            if host.exists(timeout=.15) and host.is_visible():
                icons.extend(i for i in host.descendants(title="SkynetVS Desktop",control_type="Button") if i.is_visible())
        if len(icons)>1:
            raise RuntimeError("Other SkynetVS tray icon present")
        return icons[0] if icons else None
    for attempt in range(3):
        icon=find()
        if icon:
            return icon
        bar=desktop.UI.window(class_name="Shell_TrayWnd")
        bar.child_window(title_re="Показать скрытые значки.*|Show hidden icons.*",control_type="Button").invoke()
        time.sleep(.5)
    return desktop.wait(find,5)


desktop.tray_item=tray_item
