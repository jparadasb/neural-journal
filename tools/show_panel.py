"""Show the portal QR locally on GNOME, without logging credentials."""

import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk


def show(app):
    path = Path(".private/panel.png")
    payload = subprocess.check_output(
        ["zbarimg", "-q", "--raw", str(path)], stderr=subprocess.DEVNULL
    ).decode()
    ssid = payload.split(";S:")[1].split(";")[0]
    value = payload.split(";P:")[1].split(";")[0]
    win = Gtk.ApplicationWindow(
        application=app, title="Neural Journal · Configurar el móvil"
    )
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    win.set_child(box)
    win.set_default_size(700, 720)

    def label(text):
        item = Gtk.Label()
        item.set_markup("<big>" + GLib.markup_escape_text(text) + "</big>")
        item.set_selectable(True)
        box.append(item)

    label(f"1. Conecta el móvil a la red {ssid}")
    pic = Gtk.Picture.new_for_filename(str(path.absolute()))
    pic.set_vexpand(True)
    box.append(pic)
    label("Contraseña del portal para conexión manual")
    label(value)
    label("2. Pulsa «Iniciar sesión en la red» o abre http://192.168.4.1")
    win.present()
    GLib.timeout_add_seconds(540, app.quit)


app = Gtk.Application()
app.connect("activate", show)
app.run(None)
