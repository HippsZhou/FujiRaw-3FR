# RAW Bridge

**By HippsZ · Windows x64 · v3.2 Beta**

Convert Fujifilm RAF and Sony ARW files into 3FR files for development in Hasselblad Phocus. RAW Bridge detects the camera for each file, so you can drop both formats into a single batch.

**[Download for Windows](https://github.com/HippsZhou/FujiRaw-3FR/releases/download/v3.2-beta/RAW-Bridge-v3.2-beta-Windows-x64.exe)** · [All releases](https://github.com/HippsZhou/FujiRaw-3FR/releases) · [中文版](docs/README.zh-CN.md) · [Build from source](docs/BUILD.md)

## Supported cameras

| Camera | Input | Conversion mode |
| --- | --- | --- |
| Fujifilm GFX 50R, 50S, 50S II | RAF | X1D (recommended) or X1D II |
| Fujifilm GFX 100, 100S, 100 II, 100S II, 100RF | RAF | X2D II 100C |
| Sony α7CR, α7R V | ARW | X2D II 100C · Experimental |

Use full-resolution, single-shot RAW files. Sony support is limited to 9504 × 6336 captures. Some crop modes, compression settings and camera combinations remain untested.

## Quick start

1. Download the portable EXE from **Releases**. This beta is unsigned. Keep your original RAW files.
2. Drag files or folders onto RAW Bridge. Each import replaces the current list. Folder imports read the top level only.
3. Choose an output folder or keep the default `3FR` folder next to the first input. Select a mode for GFX 50 files if needed, then start conversion.
4. Open the converted files in Phocus for rendering. Start with lens corrections disabled in Phocus, especially for files marked `_LC`.

**Lens correction** reads embedded source data to correct vignetting, distortion and lateral chromatic aberration during conversion. Files without usable parameters still convert and are marked as uncorrected. Fujifilm lenses may appear under an approximate XCD model.

**Color and metadata** depend on the conversion mode. Phocus handles the final rendering. A converted 3FR contains synthetic camera metadata and does not establish camera origin. Color matching is approximate. Phocus import and JPEG export have not been verified across the camera list.

## Explore the code

| Directory | Contents |
| --- | --- |
| [rawbridge](rawbridge/) | Windows UI, camera detection, color matching, lens correction and 3FR writers |
| [assets](assets/) | Application icon, paired chart measurements and response matrix |
| [tools](tools/) | Template preparation and calibration utilities |
| [tests](tests/) | Batch, metadata, optics and conversion checks |
| [docs](docs/) | Build instructions and Chinese user guide |

The source tree excludes the three camera templates. The [build guide](docs/BUILD.md) explains how to read them locally from the pinned v3.2 Windows release without running the EXE.

## License

Original code and documentation are available under the [MIT License](LICENSE). See [NOTICE](NOTICE) for third-party components and template information.

RAW Bridge is an independent project. It is not affiliated with Fujifilm, Sony or Hasselblad.
