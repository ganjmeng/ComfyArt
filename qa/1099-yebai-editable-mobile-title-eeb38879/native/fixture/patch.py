"""Reconstruct only the original title's sky from its surrounding genuine pixels."""

from io import BytesIO
import numpy as np
from PIL import Image, ImageFilter

SIZE = (1536, 2048)
PATCH = (128, 572, 1140, 666)
ROI = (128, 548, 1140, 784)
SOURCE_SHA = "326fc56e42eeb4c333d7b6a3f1794d90371d65863784c883e3fee1fe9a3e2240"
OLD_INK = (142, 582, 1127, 655)


def image(png):
    with Image.open(BytesIO(png)) as img:
        assert img.format == "PNG" and img.size == SIZE
        return img.convert("RGBA")


def box(mask):
    y, x = np.where(mask)
    return [int(x.min()), int(y.min()), int(x.max() + 1), int(y.max() + 1)] if len(y) else None


def layer(original):
    source = image(original).convert("RGB")
    data = np.asarray(source, dtype=np.float32)
    x, y, right, bottom = PATCH
    sample_region = source.crop(PATCH)
    luma = np.asarray(sample_region.convert("L"))
    ink = np.zeros(luma.shape, dtype=np.uint8)
    ink[6:-6, 8:-6] = 255 * (luma[6:-6, 8:-6] >= 80)
    matte = Image.fromarray(ink).filter(ImageFilter.MaxFilter(9))
    feather = np.maximum(np.asarray(matte), np.asarray(matte.filter(ImageFilter.GaussianBlur(1.4))))
    assert not (feather[0].any() or feather[-1].any() or feather[:, 0].any() or feather[:, -1].any())
    yy = np.arange(y, bottom)[:, None, None]
    weight = (yy - 565) / (677 - 565)
    outer_rows = [np.median(data[a:b, x:right], axis=0).astype(np.uint8)[None] for a, b in ((557, 573), (669, 685))]
    smooth = [np.asarray(Image.fromarray(row).filter(ImageFilter.GaussianBlur(9)), dtype=np.float32) for row in outer_rows]
    background = smooth[0] * (1 - weight) + smooth[1] * weight
    grain_offset = 103
    donor = source.crop((x, y + grain_offset, right, bottom + grain_offset))
    grain = np.asarray(donor, dtype=np.float32) - np.asarray(donor.filter(ImageFilter.GaussianBlur(2.8)), dtype=np.float32)
    fill = np.rint(np.clip(background + grain * .85, 0, 255)).astype(np.uint8)
    assert np.all(feather[luma >= 150] == 255)
    rgba = np.dstack((fill, feather))
    png = BytesIO()
    Image.fromarray(rgba).save(png, format="PNG")
    return png.getvalue(), {"feather_bbox_in_patch": box(feather > 0), "opaque_pixels": int(np.sum(feather == 255)),
                            "affected_px": int(np.count_nonzero(feather)), "grain_offset_y": grain_offset,
                            "original_bright_ink": box(luma >= 150)}
