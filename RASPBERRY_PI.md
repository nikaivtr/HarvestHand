# Raspberry Pi deployment

Use the isolated deployment bundle in [`deployment/`](deployment/). It contains
only the playable runtime, required assets, and the selected recognition model;
do not copy the full development repository to the Pi.

Follow the exact install and uninstall steps in
[`deployment/README_INSTALL.md`](deployment/README_INSTALL.md). The installer
targets 64-bit Raspberry Pi OS / Debian 12 Bookworm, verifies ARM64 and Python
prerequisites, and requires at least 2 GiB free before making changes. It uses
a private Python environment and adds a desktop launcher.

The older root-level install and run scripts now delegate to the deployment
installer and installed launcher. Raspberry Pi hardware, camera support, and
desktop integration must still be verified on the target device.
