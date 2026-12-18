import PyInstaller.__main__

PyInstaller.__main__.run([
    "vhands.py", "--onefile", "--windowed", "--name", "V-Hands",
    "--icon", "icon.ico", "--clean",
])
