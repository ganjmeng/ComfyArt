# Responsive photo review

Import the adjacent [SKILL.md](SKILL.md) as a file or as the root entry of a ZIP. This optional review uses the existing page and image tools. It has no service credentials or artwork. Only use photos you have permission to include.

## Rehearse a delivery

1. Place two photographs on the current page. Keep the originals visible and uncropped. Read their URLs from `get_canvas`. Use one for the opening image and the other for a section whose content changes with a keyboard-accessible selector.
2. Ask the agent to keep the existing copy and produce a self-contained page using `place_html`. Use `img` with a real `src` for each photo, then control framing in CSS. Keep the focal point visible when the aspect ratio changes. The ZIP exporter can rewrite local `src` and supported `srcset` attributes. It leaves CSS URLs alone.
3. Review an upright phone, a short landscape phone and a wide desktop. Check the selected tab, visible panel, keyboard focus, image framing and primary action. Try each state with motion reduced. Compare each version at the same viewport with the same photo. Record independent results for small and large sizes.
4. Save, reopen in a new browser and try **Download HTML with images (.zip)**. Inspect the proposed files before downloading. Compare the image bytes to the originals, serve the unpacked folder offline and test the actual page. ZIP container timestamps can change. Compare files inside the archive.
5. Keep the viewport, selected state, expected subject, visible result and any remaining gap together. A script can confirm that a file loaded or a control responded. Visual likeness, clarity and reading order also need review of the rendered page.
