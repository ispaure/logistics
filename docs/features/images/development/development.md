# Develop Image Tools

Image Tools provides the standalone viewer, desktop WebP compression and JPEG comment editing. Shared document readers and previews use the image pipeline independently of the Image Tools switch. Both image and comic compression commands require Image Tools and Pillow with WebP support. JPEG comment editing uses piexif.
Conversion settings determine how the worker encodes each image, then
publication checks whether the result can replace the source.

See the [desktop guide](../user/user.md) and [mobile guide](../user_mobile/user_mobile.md) for controls.

## Follow compression options

The desktop folder action **Compress Images to WebP…** opens
`Python/features/images/processing/desktop/dialogs.py:ImageCompressDialog`. It captures options
for the folder workflow and keeps results visible when work completes. The
focused fixture uses disposable images to check that resize and recursion
choices reach the worker and produce the expected files:

```sh
python3 dev.py test desktop --exact-file Python/features/images/tests/desktop/test_image_folder_dialog.py
```

## Compression and publication

`services.image_tools.compress_folders()` validates roots, skips links and hidden inputs, deduplicates overlaps and reports individual failures. Cancel after the current file. The dialog excludes existing WebP by default. Legacy APIs keep WebP eligible unless opted out.

`commonUtils.formats.image_conversion.ImageFile.compress()` uses commonUtils for encoding and chroma. WebP normally preserves alpha, ICC and EXIF with orientation and resized dimensions normalized. The dialog preserves animated and multipage inputs by default. Explicit preservation conflicts with always-keep. With the preservation argument omitted, API always-keep may encode the first frame.

Keep verified exclusive dot-stage output only below 75% of source size or on override. Same-path replacement is atomic. New-path publication uses an exclusive hard link or exclusive copy, cleaning partial copies on failure. Recheck source revision before deleting it. `ExifCommentsDialog` calls `commonUtils.integrations.wrappers.piexifWrapper.set_jpg_exif_comments_batch()` and keeps a `.before-comments` backup on the first changed edit.

## Compression regression coverage

Run `python3 dev.py test-owner images`. Under `Python/features/images/tests/desktop/`, use `test_image_folder_tool.py` for scan/cancel, `test_image_staging.py` for publication and `test_image_audit_fixes.py` and `test_image_alpha.py` for revisions, multiframe and transparency.

## Viewer and camera

- `services/documents/raster/pipeline.py` selects the decoder for desktop viewers and previews, mobile image canvases and Toga artwork. Pillow supplies desktop pixels for images and comic pages. Qt handles formats Pillow cannot open and provides the desktop compatibility path. The mobile Go bridge shares decoding with local, remote and protected thumbnails. The bridge hands premultiplied RGBA to iOS and Android, and the platform handles drawing. Explicitly color-tagged JPEG, PNG and WebP images and images beyond the Go decoder's bounds use the platform path on mobile. Android also uses its sampled decoder for larger sources to avoid copying a large RGBA buffer through Java.
- iOS displays still artwork using the layer-backed `CommonUtilsRasterView`. The reader, magnifier and external display share the view, and the phone settings can restore `UIImageView` independently of the decoder. For development, set `LOGISTICS_USE_PLATFORM_IMAGE_DECODER=1` or `LOGISTICS_USE_UIKIT_IMAGE_VIEW=1` before launching. Mobile preferences apply at restart. Camera and photo-library imports retain their capture, orientation and color-conversion pipelines. Web documents retain browser animation for GIF embeds. Markdown converts BMP, TGA and TIFF attachments to bounded PNG for the WebView.
- `services/documents/raster/validation.py` keeps existing comic, PDF and EPUB image limits of 8 MiB, 8192 pixels per axis and 16 megapixels. Standalone mobile image viewing reads with `VIEWER_READ_LIMIT` and validates dimensions without that cap. The Android viewer reduces bitmaps to fit its 100 MB drawing ceiling. Animated WebP remains outside the standalone reader policy. Providers still own file access and retire private images when access is revoked.
- Check the format and switch cases in `test_viewer_orientation.py`, `test_image_documents.py` and the Go bridge raster tests. Verify pinch, magnification and external display on native devices when validating a release. Compare peak memory and time to first draw on the same large JPEG and WebP with each decoder when measuring performance.
- iOS Home calls `mobile/burst_camera.py` and `mobile/ios/BurstCamera.m`. Update native source and permission packaging via `mobile_build/build_support/camera_build.py`. Requests run at 1–30 per second subject to backpressure. Encoded originals stay in `Documents/Local/Camera Pending` until Photos confirms. Failed saves stop capture and leave local files. Run `python3 dev.py test mobile --exact-file Python/features/images/tests/mobile/test_burst_camera.py`. Capture, switching and achieved rate require an iPhone.
