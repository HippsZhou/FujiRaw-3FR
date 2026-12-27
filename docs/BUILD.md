# Build RAW Bridge on Windows

The reference build uses 64-bit Python 3.10.6 with Tcl/Tk on Windows. Run the following PowerShell commands from the repository root.

## 1. Set up Python

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. Prepare camera templates

Download the [original v3.2 Windows release](https://github.com/HippsZhou/FujiRaw-3FR/releases/download/v3.2-beta/RAW-Bridge-v3.2-beta-Windows-x64.exe) to your Downloads folder. Keep it outside the repository. Adjust the path if needed.

```powershell
$exe = "$HOME\Downloads\RAW-Bridge-v3.2-beta-Windows-x64.exe"
.\.venv\Scripts\python.exe -m tools.prepare_templates $exe
```

The helper verifies the EXE and all three data files by SHA-256. It reads the local archive without launching it. It writes only `assets/layout.bin`, `assets/x1d.bin` and `assets/x2dii.bin`. Running the command again leaves matching files alone. A different build will fail verification.

The application needs these runtime files. They contain camera-specific metadata and are excluded from version control. See [NOTICE](../NOTICE). The rebuilt EXE includes them, so review any binary distribution separately.

## 3. Test and run

```powershell
.\.venv\Scripts\python.exe -m tests.test_batch
.\.venv\Scripts\python.exe -m tests.check_optics
.\.venv\Scripts\python.exe -m rawbridge.calibration20
.\.venv\Scripts\python.exe run.py
```

To check file headers without opening the desktop interface, use the following command with your own input paths.

```powershell
.\.venv\Scripts\python.exe run.py --check-import "D:\Photos\A.RAF" "D:\Photos\B.ARW"
```

## 4. Build the executable

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm RAWBridge.spec
& ".\dist\RAW Bridge by HippsZ.exe" --auto "D:\Photos\3FR" "D:\Photos\A.RAF"
```

Use `--auto-lc` for lens correction. For the GFX 50 series, `--classicii` and `--classicii-lc` select X1D II. Sony and GFX 100 inputs always use X2D II.

For optional full conversions, run `python -m tests.check100` with the EXE path and one or more full-resolution sample paths in the same environment. The first, third and subsequent odd-numbered samples require valid lens correction parameters. The checks use temporary output files.

## Calibration

The runtime uses the bundled measurements and fitted coefficients. GFX 50 models share a GFX 50R/X1D reference, GFX 100 models use a GFX100RF/X2D II reference, and Sony models use an α7CR/X2D II reference. The Sony path applies +0.75 EV.

`tools/calibrate100.py` uses fixed patch coordinates for a specific DPReview daylight pair. It writes experimental outputs under `build/calibration/`. Running this utility is unnecessary for normal builds.
