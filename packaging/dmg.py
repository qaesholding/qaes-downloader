"""Drag QaesDownloader onto Applications to install."""
files = ["dist/QaesDownloader.app"]
symlinks = {"Applications": "/Applications"}
icon_locations = {"QaesDownloader.app": (134, 128), "Applications": (410, 128)}
window_rect = ((180, 160), (544, 268))
background = "#eeeaff"
icon_size = 96
text_size = 13
format = "ULFO"
badge_icon = "build/QaesDownloader.icns"
