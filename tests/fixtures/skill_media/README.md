# Offline skill media

`skill_media_fixture.py` matches complete immutable review-assets URLs. For the thumbnail cover and both Yingzao examples, the main checkout already contains the pinned WebP bytes at `643/wash/thumbnail/cover.webp` and `812/wash/yingzao/examples/`. The local poster cover and synthetic style-transfer card cover exercise image decoding for pins whose original files are absent from the checkout.

The two H.264 clips are synthetic, with moving labels and the template dimensions recorded in `src/skills.ts`. `poster-motion.mp4` is 1112×834 and `frame-transition.mp4` is 720×1280. Their poster images are resized first frames. They can be regenerated with FFmpeg using a 2-second, 12-fps color source, a moving `drawtext` overlay, `libx264`, `yuv420p`, and `+faststart`. The browser tests require native playback and independently check the requested URLs and decoded dimensions.
