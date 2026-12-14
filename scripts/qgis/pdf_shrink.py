"""Shrink a PDF: round path coordinates, and re-encode the page images smaller.

QGIS writes every path coordinate with about nine decimals. On a 150 dpi atlas page one drawing
unit is already 1/150 in, so the extra digits are noise that costs megabytes. This module rounds
only the operands of the path-construction operators (m, l, c, v, y, re) to a grid of GRID_PT
points in page space. Colors, transforms, text and images are left exactly as they were.

Paths can sit inside a scaled transform (`a b c d e f cm`), where one unit is bigger than on the
page. The rounding therefore tracks the current scale through q / Q / cm and picks the number of
decimals that keeps the step at or below GRID_PT on paper.

Assumes QGIS's layout: one operator per line, with q, Q and cm on their own lines (or several
q/Q tokens on one line). Lines that don't look like that are copied unchanged.

Images: the only big image on a page is the hillshade (a 10 m DEM is about 30 dpi of detail at
1:12,000, rendered at 150 dpi). shrink_images resamples it to IMAGE_SCALE of its pixel size with
LANCZOS and saves it as JPEG at IMAGE_QUALITY, which is smaller and smoother than the original.
"""
import math
import re

GRID_PT = 0.1    # rounding step on paper, in points (0.0014 in, 0.035 mm; a 150 dpi pixel is 0.48 pt)
IMAGE_SCALE = 2 / 3
IMAGE_QUALITY = 75
IMAGE_MIN_WIDTH = 800   # leave small images (icons) alone
PATH_OPS = {'m', 'l', 'c', 'v', 'y', 're'}
NUMBER = re.compile(r'^[-+]?(\d+\.?\d*|\.\d+)$')


def decimals_for(scale_pt):
    """Decimals needed so one rounding step is <= GRID_PT points at this scale (points per unit)."""
    if scale_pt <= 0:
        return 6
    return max(0, math.ceil(math.log10(scale_pt / GRID_PT)))


def format_number(value, nd):
    """`value` with at most `nd` decimals and no trailing zeros ('12.5', '3', '-0.25')."""
    text = f'{value:.{nd}f}'
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return '0' if text in ('-0', '') else text


def round_paths(content):
    """Return the page content stream text with path coordinates rounded (see module docstring)."""
    scale_stack = [1.0]          # points per drawing unit; PDF user space starts at 1 pt
    out = []
    for line in content.split('\n'):
        tokens = line.split(' ')
        op = tokens[-1]
        operands = tokens[:-1]
        if op in PATH_OPS and operands and all(NUMBER.match(t) for t in operands):
            nd = decimals_for(scale_stack[-1])
            line = ' '.join([format_number(float(t), nd) for t in operands] + [op])
        elif op == 'cm' and len(operands) == 6 and all(NUMBER.match(t) for t in operands):
            a, b = float(operands[0]), float(operands[1])
            scale_stack[-1] *= math.hypot(a, b)       # length of the transformed unit x vector
        elif all(t in ('q', 'Q') for t in tokens if t):
            for t in tokens:
                if t == 'q':
                    scale_stack.append(scale_stack[-1])
                elif t == 'Q' and len(scale_stack) > 1:
                    scale_stack.pop()
        out.append(line)
    return '\n'.join(out)


def shrink_writer_pages(writer):
    """Round the path coordinates on every page of a pypdf PdfWriter and recompress the streams."""
    from pypdf.generic import DecodedStreamObject
    for page in writer.pages:
        contents = page.get_contents()
        if contents is None:
            continue
        text = contents.get_data().decode('latin-1')     # PDF operators are bytes; latin-1 round-trips
        stream = DecodedStreamObject()
        stream.set_data(round_paths(text).encode('latin-1'))
        page.replace_contents(stream)
        page.compress_content_streams(level=9)


def shrink_images(writer):
    """Resample each large page image to IMAGE_SCALE and save it as JPEG at IMAGE_QUALITY."""
    from PIL import Image
    for page in writer.pages:
        for img in page.images:
            im = img.image
            if im.width < IMAGE_MIN_WIDTH:
                continue
            size = (round(im.width * IMAGE_SCALE), round(im.height * IMAGE_SCALE))
            img.replace(im.convert('RGB').resize(size, Image.LANCZOS), quality=IMAGE_QUALITY)
