# HarvestHand Raspberry Pi Deployment Report

## Audit status

The runtime audit was completed before preparing the deployment bundle. This is
a deployment-only change: game mechanics, chapter data, recognition thresholds,
and the selected model are not being changed.

## Runtime entry point and paths

- The game loop starts in `main.py`; `run_game_experimental.py` selects the
  current model and then runs the game.
- The game loads artwork from `img/` through `config.IMG_DIR = "img/"`. The
  deployment launcher must set the working directory to the app directory
  before starting the game.
- `player_data.py` uses the Windows application-data directory on Windows and
  `$XDG_DATA_HOME/harvesthand` (normally `~/.local/share/harvesthand`) on Linux.
  The install and uninstall scripts must leave this save directory alone.
- The game requires a graphical desktop session. The default fullscreen
  preference is enabled.
- Audio is synthesized in `audio_manager.py` using Pygame's mixer; no external
  audio files or executables are required.
- No HTTP client, external API, or runtime download was found in the game
  modules.

## Runtime dependencies

The current project requirements are declared in
`CardScanner-v13/requirements.txt`:

- `pygame-ce >= 2.5`
- `numpy >= 2.0`
- `opencv-python >= 4.10`

The Python standard library supplies the other imported modules. No
TensorFlow, PyTorch, or separate ML runtime is used.

The installer supports Raspberry Pi OS Bookworm with Python 3.11 and Raspberry
Pi OS Trixie with Python 3.13. PyPI metadata was checked for ARM64 wheels
compatible with each CPython version:

- Bookworm/Python 3.11 uses `requirements-arm64.txt`: `pygame-ce 2.5.8`,
  `numpy 2.0.0`, and `opencv-python-headless 4.10.0.84`.
- Trixie/Python 3.13 uses `requirements-arm64-py313.txt`: `pygame-ce 2.5.8`,
  `numpy 2.1.3`, and `opencv-python-headless 4.10.0.84`.
- Python 3.13 ARM64 wheels are available for Pygame and NumPy; OpenCV provides
  an AArch64 `abi3` wheel.

The installer selects the requirements file from the detected OS/Python pair
and forces the official PyPI index with binary wheels only. This avoids
falling back to system packages or attempting an unexpected OpenCV source
build. The headless OpenCV wheel is appropriate because the game uses Pygame
for display and does not call OpenCV window APIs; recognition still requires
OpenCV camera capture and image-processing functions.

The exact ARM64 wheels were downloaded and their ELF dependencies inspected.
Pygame's wheel bundles SDL2, SDL_image, SDL_mixer, SDL_ttf, FreeType, and its
codec/audio libraries. SDL can still dynamically load host audio and display
backends, so the installer checks for ALSA, PipeWire, PulseAudio, Wayland,
EGL/GL, DRM/GBM, DBus, udev, and X11 runtime packages. Trixie uses the
`libasound2t64` and `libpipewire-0.3-0t64` package names; Bookworm uses the
non-t64 names.

The NumPy and OpenCV wheels bundle OpenBLAS and the OpenCV/FFmpeg libraries
they use. Their remaining ELF dependencies are the base C runtime,
`libgcc-s1`, `libstdc++6`, and `zlib1g`, which the installer also checks. No
compiler or development headers are needed because the installer accepts
binary wheels only. Optional OpenCL acceleration is not installed or required
for the scanner.

Deployment version 1.0.1 upgrades a recognized 1.0.0 installation in place.
The installer records the OS/Python runtime target separately and only skips
installation when that marker, the venv interpreter, and the launcher all
match. An old or mismatched runtime gets a fresh staged venv; saved player data
remains outside the installation directory.

Wheel availability is metadata evidence, not proof of installation or runtime
success on target hardware. The installer verifies imports and key recognition
APIs after installation; camera, desktop, audio, and gameplay checks still
need to be completed on each target Pi.

## Recognition pipeline and model

1. `cardscan.camera.OpenCVCamera` obtains live frames with
   `cv2.VideoCapture`.
2. The camera adapter converts BGR frames to RGB and wraps them as Pygame
   surfaces. The preview is rendered in the game's Pygame window.
3. `cardscan.preprocess` and `cardscan.detect` use OpenCV and NumPy for
   boundary detection, marker-guided crops, and perspective correction.
4. `cardscan.marker` reads ArUco marker IDs and card identity configuration.
   `cardscan.features` builds the card feature vector; classification uses the
   JSON samples and thresholds through `cardscan.model` and
   `cardscan.targeted_verification`.
5. Chapter/action completion remains handled by the existing chapter scanner
   callbacks. This deployment does not retrain the model or alter recognition
   thresholds.

The selected model is
`CardScanner-v13/cardscan/card_model.json` (225,985,809 bytes). Its SHA-256 is
`A3BEAE02514A4DCF16C32C9425A80DC71E0B2E90F008B2626BFEBAE7E47D6238`.
It contains 18 classes, feature version 13, threshold 0.5, and margin 0.2.
The current runtime preprocessing version is also 13, and the model loaded
successfully in the Windows development environment. The bundle also needs
`cardscan/marker_ids.json` and `cardscan/target_verification.json`.

The deployment package excludes training samples, training scripts, lab
reports, diagnostics, Git history, and the development virtual environment.
The game needs chapter modules, but not sample-photo folders for inference.
The current source datasets are multi-gigabyte; none will be copied into the
deployment app.

## Deployment strategy and storage

PyInstaller will not be run on Windows to produce an ARM64 executable. The
deployment is a self-contained app directory with a private Python virtual
environment created by the Raspberry Pi installer. The launcher invokes that
environment directly, so the player does not activate a venv or run Python
manually. This keeps native packages on their target architecture and avoids
including development tools in the app bundle.

The staged runtime package contains 459 files totalling 450.66 MiB before
Python packages: `img/` is 224.73 MiB, `assets/` is 7.97 MiB, `fonts/` is
0.06 MiB, chapter modules are 0.89 MiB, and the selected model is 215.52 MiB,
plus source files and configuration. The three pinned ARM64 wheel downloads
total approximately 53 MiB; their expanded size and system-library needs vary
by target.

The installer will require at least 2 GiB free on the destination filesystem
before it installs or downloads anything. This is a conservative safety
threshold covering the app, private environment, package installation, and
temporary headroom; it is not a measured Pi install size. The reported 1.1 GiB
free on the current Pi is below that threshold, so the installer must stop
without changing the system.

## Packaging validation

- Corrected five Lucas character image references in the staged Linux package
  to match the exact case of the existing filenames. The Windows source tree
  remains unchanged.
- Audited 212 quoted asset-path candidates against the staged package using
  case-sensitive path checks; all resolved, including the ingredient-puzzle
  backgrounds under `minigames/ingredient_puzzle/`.
- Parsed all 60 staged Python files and passed eight targeted action/chapter
  scanning tests against the staged runtime.
- `bash -n` passed for the deployment installer, uninstaller, and root-level
  Raspberry Pi wrapper scripts. `git diff --check` passed.

## Compatibility limitations and validation boundary

- The live camera path uses OpenCV device index 0 / V4L2-compatible capture.
  USB cameras exposed as video devices are the intended path. CSI camera
  availability depends on the Raspberry Pi camera stack exposing a compatible
  device; this must be verified on the target hardware.
- Resolution, camera permissions, display/fullscreen behavior, audio output,
  desktop integration, and performance have not been tested on Raspberry Pi
  hardware.
- The Windows environment verified the model/runtime version match and
  ArUco availability. These results do not constitute ARM64 or physical-device
  validation.
- Normal gameplay is designed to work offline after installation. Initial
  dependency installation may require network access to apt and PyPI.
