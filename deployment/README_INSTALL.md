# Install HarvestHand on Raspberry Pi

This deployment bundle contains the playable game, its runtime assets, and the
same v13 recognition model selected by the experimental Windows launcher. It
does not contain training photos, research outputs, Git history, or development
tools.

## Requirements

- Raspberry Pi running 64-bit Raspberry Pi OS / Debian 12 (Bookworm) with
  Python 3.11, or Raspberry Pi OS / Debian 13 (Trixie) with Python 3.13.
- A desktop session.
- At least **2 GiB free on the installation filesystem after copying this
  package**. The installer checks this before using apt, copying the app, or
  downloading Python packages. A Pi reporting about 1.1 GiB free will be
  refused; free more space or expand the filesystem first.
- Internet access for the initial installer to obtain ARM64 Python wheels from
  PyPI and, if needed, `python3-venv`, Picamera2, and runtime libraries from
  apt. Normal gameplay does not require internet.
- A USB camera exposed as a video device, or a Raspberry Pi CSI camera
  supported by Picamera2. Camera access is optional for navigating the menus,
  but required for scanning cards. The installer offers to install
  `python3-picamera2` when available from the configured apt sources; USB
  scanning remains available when the package is absent.

## Install

1. Copy the `deployment` directory to the Pi, for example to
   `~/Downloads/HarvestHand-Pi`.
2. Open a terminal in that copied directory and run:

   ```bash
   bash install.sh
   ```

3. If prompted, approve installation of the small system prerequisites with
   `apt`, including Picamera2 when available and missing SDL display/audio
   backend libraries. The installer creates a private Python environment,
   installs only binary ARM64 wheels, verifies Pygame/OpenCV/ArUco and the
   bundled model, checks Picamera2 if present, and registers the desktop
   launcher.
4. Open **HarvestHand** from the Applications menu or the desktop icon. The
   game opens in its normal Pygame window; no terminal or manual venv
   activation is needed for normal play.

The application is installed in `~/.local/lib/harvesthand`. Player profiles
and progress remain in `~/.local/share/harvesthand` (or the configured
`XDG_DATA_HOME`) and are not overwritten by installation or removed by
uninstallation. Version 1.0.2 upgrades recognized 1.0.0 and 1.0.1
installations in place and rebuilds its private Python environment for the
detected OS/Python pair. Other installed versions must be uninstalled first.

## Uninstall

From this deployment directory, run:

```bash
bash uninstall.sh
```

The script asks for confirmation, removes only the application directory and
its HarvestHand launchers, and preserves saved game data.

## Runtime packages

The installer selects a pinned ARM64 requirements file for the supported
OS/Python pair: `requirements-arm64.txt` for Bookworm/Python 3.11 and
`requirements-arm64-py313.txt` for Trixie/Python 3.13. The OpenCV headless
distribution is used because the game renders the camera preview with Pygame
and does not use OpenCV's own window APIs. It retains OpenCV camera capture,
image processing, and ArUco functionality.

The installer forces the official PyPI index and binary-only installation so
it does not accidentally select older Raspberry Pi system packages or attempt
to compile packages on the Pi. It checks for the native libraries used by
OpenCV and SDL's ALSA, PipeWire, PulseAudio, Wayland, EGL/GL, DRM/GBM, and X11
backends, and offers to install any missing packages with `apt`.

The camera adapter requests 60 FPS and continuously captures in a background
thread. Recognition runs the original full-resolution scanner update loop in a
separate worker, so expensive image processing does not block the Pygame draw
loop. The UI preview reads the newest camera frame separately, downsizes it to
at most 640×360, caches the fitted surface, and refreshes it at a 30 FPS target.
Each captured frame has a monotonic sequence ID and timestamp; recognition
processes each available ID at most once and uses the captured-frame interval
for scanner timing. Camera and scanner diagnostics can be enabled with
`HARVESTHAND_CAMERA_DIAGNOSTICS=1`; a summary of capture, recognition, and
preview rates, processing times, and skipped frames is written to stderr every
five seconds while scanning.

The camera driver and selected resolution determine the actual capture rate;
unsupported modes fall back to the device's negotiated rate. On Linux, camera
discovery tries Picamera2 first when installed, then OpenCV video devices.
SDL touch-to-mouse synthesis is disabled, and remaining paired or rapid
duplicate pointer events are filtered to prevent one tap from activating
controls in both the current and newly opened panel.

## Verify and launch

From a terminal in the desktop session, verify the installed package imports:

```bash
~/.local/lib/harvesthand/.venv/bin/python -c 'import pygame, numpy, cv2; print("pygame-ce", pygame.version.ver, "NumPy", numpy.__version__, "OpenCV", cv2.__version__, "ArUco", hasattr(cv2, "aruco"))'
```

Then launch the game:

```bash
~/.local/lib/harvesthand/launch.sh
```

## Verification checklist

The installer checks Python package imports, OpenCV ArUco availability, model
loading, and model/preprocessing version compatibility. The following checks
still need to be performed on the actual Pi; they are not claimed as tested by
this Windows build:

- Launch from the desktop menu and desktop icon; confirm the main menu renders.
- Navigate chapters and minigames, then exit and relaunch.
- Confirm settings, profiles, and chapter progress persist.
- Confirm sound output and fullscreen/display behavior.
- Connect the intended camera and verify that the OS exposes it as a video
  device; complete one crop-card scan and one action-card scan.
- Compare scan results against the same sample cards used on Windows.
- Disconnect internet and confirm normal gameplay and local model loading.

For a USB camera, check whether a device exists with:

```bash
ls -l /dev/video*
```

The installer does not reconfigure the camera stack or enable a camera
interface that is disabled in Raspberry Pi OS settings.

## Troubleshooting

- **Installer says there is not enough space:** it stops before installing
  packages or copying application files. Increase free space; do not bypass the
  check on a nearly full root filesystem.
- **Installer says no binary wheel is available:** it stops rather than trying
  a source build. Confirm a supported 64-bit Bookworm/Python 3.11 or
  Trixie/Python 3.13 combination and network access to PyPI.
- **Camera unavailable:** check camera permissions and confirm the camera is
  enabled in Raspberry Pi OS. Picamera2 is installed by the installer when
  available; USB cameras are found through OpenCV video devices. This does not
  indicate that the bundled model is missing.
- **Desktop icon does not launch on first click:** some desktop environments
  require a one-time “Allow Launching” action for a copied desktop shortcut.
