#!/usr/bin/env python3
"""Regenerate mobile artwork from the project's original frontend SVG.
Developer-only prerequisites: Inkscape and Pillow. No network accesses.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from PIL import Image

root = Path(__file__).resolve().parents[1]
svg = root.parent / 'frontend' / 'public' / 'icon.svg'
with TemporaryDirectory() as temp:
    raster = Path(temp) / 'icon.png'
    subprocess.run(['inkscape', str(svg), '--export-width=1024', '--export-height=1024',
                    f'--export-filename={raster}'], check=True)
    with Image.open(raster) as source:
        logo = source.convert('RGBA')


def draw(size, fraction, transparent=False):
    bg = Image.new('RGBA', (size, size), (0, 0, 0, 0) if transparent else '#171126')
    side = round(size * fraction)
    img = logo.resize((side, side), Image.Resampling.LANCZOS)
    offset = (size - side) // 2
    bg.alpha_composite(img, (offset, offset))
    return bg if transparent else bg.convert('RGB')


res = root / 'android/app/src/main/res'
for density, legacy, adaptive in (('mdpi', 48, 108), ('hdpi', 72, 162),
                                  ('xhdpi', 96, 216), ('xxhdpi', 144, 324),
                                  ('xxxhdpi', 192, 432)):
    directory = res / f'mipmap-{density}'
    for name in ('ic_launcher.png', 'ic_launcher_round.png'):
        draw(legacy, 0.94, True).save(directory / name, optimize=True)
    draw(adaptive, 0.56, True).save(directory / 'ic_launcher_foreground.png', optimize=True)
ios = root / 'ios/App/App/Assets.xcassets'
draw(1024, 0.80).save(ios / 'AppIcon.appiconset/AppIcon-512@2x.png', optimize=True)
for path in (ios / 'Splash.imageset').glob('*.png'):
    draw(2732, 0.25).save(path, optimize=True)
