"""Probe the existing shared feather as an inward-only blend."""
import numpy as np

from ComfyArt.api import wavespeed


def inward_alpha(mask, radius):
    return np.clip(1.0 - wavespeed.feather_mask(1.0 - mask, radius), 0.0, mask)


def with_feather(radius, original):
    def paste(orig, mask, box, result):
        size = (box["w"], box["h"])
        original_alpha = wavespeed.mask_array(mask, size)
        inward = inward_alpha(original_alpha, radius)
        return original(orig, wavespeed.mask_png(inward), box, result)
    return paste
