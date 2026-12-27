"""Launch RAW Bridge or use the command line conversion flags."""
from rawbridge import ASSETS


if __name__ == "__main__":
    if not all((ASSETS / name).is_file() for name in ("layout.bin", "x1d.bin", "x2dii.bin")):
        raise SystemExit("Missing camera templates. Follow docs/BUILD.md to run tools.prepare_templates.")
    from rawbridge.fujiraw import main

    main()
