#!/usr/bin/python
# Starts blueman so that a left click on its tray icon opens the menu, not the manager window.
# Without arguments it is the applet, with "tray" the icon that the applet starts.
import gettext
import os
import sys

gettext.textdomain("blueman")

from blueman.Functions import create_logger, set_proc_title

create_logger(30, "blueman", syslog=False)

if sys.argv[1:] == ["tray"]:
    from blueman.main.Tray import BluemanTray
    from blueman.main.indicators.StatusNotifierItem import StatusNotifierItemService

    StatusNotifierItemService.ItemIsMenu = True
    set_proc_title("blueman-tray")
    app = BluemanTray()
else:
    from blueman.main.Applet import BluemanApplet
    from blueman.plugins.applet import StatusIcon

    launch = StatusIcon.launch

    def launch_tray(cmd, **kwargs):
        if cmd == "blueman-tray":
            return launch(os.path.abspath(__file__) + " tray", system=True, **kwargs)
        return launch(cmd, **kwargs)

    StatusIcon.launch = launch_tray
    set_proc_title("blueman-applet")
    app = BluemanApplet()

app.run()
