# LinkedIn mobile avatar occlusion

This replay measures the archived editable ComfyArt direction C preview for #1116 and #1118. The right direction is unselected. The Lovart historical C final belongs to an earlier selected workflow and is available in the original comparison bundle.

The exact 1584 × 396 PNG and its original rendering receipt are in `input/`. The replay checks all 253 integer offsets of a 1332 px crop. The row masks use actual RGB pixels from the original PNG. Figure thumbnails use a 390 px simulated viewport.

- An avatar fixed to the source artwork leaves the text visible in 253 of 253 crops.
- A circular avatar fixed to the viewport leaves the text visible in 142 of 253 crops.
- A rectangular avatar reservation fixed to the viewport leaves the text visible in 50 of 253 crops.

The two viewport masks are explicit simulations. LinkedIn publisher geometry and the right final delivery are HOLD.

Run `python -B audit_avatar.py --archive input --check` with Pillow and NumPy installed. Then run `sha256sum -c SHA256SUMS`. The figure replay also uses the DejaVu Sans fonts described by the script.

[Original Lovart and ComfyArt comparison](https://github.com/ganjmeng/ComfyArt/tree/92168382c3876597dc7e890ad87fa976b25be285/qa/1118-linkedin-c-mobile-offset-cab4557f)
