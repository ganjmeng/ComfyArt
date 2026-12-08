# Shared raster export scale and a native two-image comparison

The original browser download from the selected 2048×1152 artboard at PNG 1x measured 4096×2304. The dialog passed its selected scale and tldraw applied its default bitmap pixel ratio of 2 as well. The [original failing JUnit](negative/browser.xml) preserves the failure. The [before and after preview](native-1x-red-green.jpg) displays thumbnails of both actual downloads at the same width. [Physical sizes and original hashes](native-1x-dimensions.json).

The scoped change sets bitmap pixel ratio to 1 for PNG, JPG and the bitmap embedded in PDF. The typed scale controls output dimensions. SVG and PPTX retain their existing paths. The standalone candidate `5bd017504d88df8bb453dc0c319dd6b51cd15076` is based on main `9db927553255a86a232e4efd698da977db7cac9e`. It includes a real browser regression at explicit 1x and 2x plus the updated existing export-format assertions. [Build and 11 targeted passes](export-main-targeted.log).

## Native project replay with the paid KIGU source pair

The isolated integration candidate `24f90c5d` opened the regular editor and used its native image-shape, frame, vector and text APIs. The replay started by attaching the two approved original JPEG files through the Composer picker. The 2048×1152 board uses two 1024×1152 images that share their corresponding source asset IDs and use new image shape IDs. Sources retain their original canvas positions and hashes. Both panels use x=0.01555555… to x=0.90444444… and y=0 to 1, an offset which keeps both tabletop corners, cup and three pencils visible. The four editable copy layers are 翻新前, 翻新后, 木语工坊 KIGU and 效果示意 · 非实拍.

The actual project endpoint persisted the artboard and all its children. After an ordinary reload, both images reused the same assets and retained their crop. The exact disclosure opened in the native text editor. The PNG 1x download was 2048×1152 both times with an identical SHA-256. Explicit PNG 2x measured 4096×2304. JPG 1x and the PDF page and embedded JPEG measured 2048×1152. The replay made zero supplier quotes and zero generation submissions. [Native evidence](native/evidence.json) · [Saved project snapshot](native/project-snapshot.json) · [Browser report](native/browser.xml).

![Reopened editable canvas](native/03-reopened-native-board.png)

![Chinese disclosure selected in native text editor](native/04-native-disclosure-editable.png)

The [replay](replay/) is an isolated proof and uses the app's existing editor APIs. It contains no production fixture code. Run it with a clean ComfyArt checkout including a built dist and installed test dependencies, Chromium at /usr/bin/chromium, and the two reviewed source JPEGs. Set CA_COMPARE_CHECKOUT, CA_COMPARE_BEFORE, CA_COMPARE_AFTER, CA_COMPARE_HARNESS and CA_COMPARE_PYTHON to point at that checkout, source images, the replay folder, and the installed test Python. Then run `bash replay/run.sh /absolute/path/to/fresh-output`. The replay pins source hashes and requires loopback only. The full bitmap and PDF downloads remain in the local evidence paths and their hashes are included here.

## Shared tool boundary

The Agent MCP can already create frames, vector shapes and editable text. Its frame and shape tools can move an image, but cannot make an independent cropped placement from an existing canvas source. An explicit use of the existing image clone and crop behavior would close the gap. The shared operation needs an existing source image shape ID, a destination frame ID, a frame-local destination rectangle and source crop bounds in 0–1 coordinates. It should validate the source and bounds before writing, create one image shape with the existing asset ID, preserve the original placement, and return the new shape ID. The layout replay does not add this tool or change skill-specific logic.
