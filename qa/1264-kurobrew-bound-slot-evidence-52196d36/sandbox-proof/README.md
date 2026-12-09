# Reviewed HTML fragment regression

Run `bash run.sh /path/to/receipt.json` in Linux with Chromium, the Playwright Python dependency and a C compiler. The test serves only a loopback fixture. The browser route and process guard forbid other HTTP origins. It records no browser host, temporary port or Blob ID.

The Chromium 156 receipt compares four carriers for the same local HTML.

- Protected `srcdoc` navigates to the parent route within its frame and loses the original content.
- Protected Blob with an opaque sandbox preserves the old DOM but blocks the fragment and does not scroll.
- Protected UTF-8 Blob with only `allow-same-origin` retains the exact document, updates its fragment, scrolls to the Chinese target, blocks the authored script, and rejects access after its Blob URL is revoked.
- The ordinary HTML control keeps script-enabled `srcdoc`.

The observation covers Chromium's iframe behavior. The product applies this carrier through shared `HtmlFrame` on the canvas and modal. Production protected HTML additionally relies on its trusted server verifier and restrictive CSP. Download remains a separate retrieval of that verified HTML.
