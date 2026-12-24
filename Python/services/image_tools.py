"""Logistics folder selection and retention rules for reusable image operations."""

from pathlib import Path

from commonUtils.filesystem import directories, files
from commonUtils.filesystem.traversal import natural_path_key, scan_directory
from commonUtils.formats.image_conversion import IMAGE_EXTENSIONS, ImageFile, convert_to_webp
from commonUtils.integrations.wrappers import piexifWrapper
from commonUtils.runtime.diagnostics import Severity, log
from commonUtils.runtime.operations import run_batch

from .folders.safety import require_safe_folder

image_file_cls_supported_ext_lst = IMAGE_EXTENSIONS
default_path_to_convert_img = Path(files.get_user_home_dir(), 'Images2Convert')
set_jpg_exif_comments_batch = piexifWrapper.set_jpg_exif_comments_batch


def get_default_compression_path() -> Path:
    """Return the default directory used by the image-compression tool."""

    return default_path_to_convert_img


def batch_compress_to_webp(
        target_dir: str | Path,
        recursive: bool,
        always_keep_compressed: bool,
        quality_color: int,
        quality_grayscale: int,
        max_long_edge: int | None,
        max_height: int | None,
        preserve_animated_and_multipage_originals: bool | None = None,
        exclude_webp: bool = False):
    """Batch compress supported images to WEBP."""

    return batch_compress_image(
        target_dir=target_dir,
        recursive=recursive,
        always_keep_compressed=always_keep_compressed,
        img_quality_color=quality_color,
        img_quality_grayscale=quality_grayscale,
        img_max_long_edge=max_long_edge,
        img_max_height=max_height,
        preserve_animated_and_multipage_originals=preserve_animated_and_multipage_originals,
        exclude_webp=exclude_webp
    )


def set_jpg_exif_comments(target_dir: str | Path, recursive: bool, comments: str) -> None:
    """Set the EXIF Comments field on JPG files in a directory."""

    piexifWrapper.jpg_batch_set_exif_comments(
        target_dir=target_dir,
        recursive=recursive,
        comments=comments
    )


def validate_compression_options(
    always_keep_compressed: bool, preserve_animated_and_multipage_originals: bool
) -> bool:
    if always_keep_compressed and preserve_animated_and_multipage_originals:
        log(
            Severity.ERROR,
            "Image compression",
            "Preserve animated and multipage originals cannot be used at same time as always keep compressed images.",
        )
        return False
    return True


def compress_image(
    img_file_cls,
    *,
    always_keep_compressed,
    img_quality_color,
    img_quality_grayscale,
    img_max_long_edge,
    img_max_height,
    preserve_animated_and_multipage_originals,
):
    """Apply Logistics' protected-folder and source-retention policy."""
    require_safe_folder(img_file_cls.path.parent, recursive=False)
    return convert_to_webp(
        img_file_cls,
        quality_color=img_quality_color,
        quality_grayscale=img_quality_grayscale,
        max_long_edge=img_max_long_edge,
        max_height=img_max_height,
        preserve_multiframe=preserve_animated_and_multipage_originals,
        maximum_size_ratio=None if always_keep_compressed else 0.75,
        replace_source=True,
    )


def compress_folders(target_dirs, *, recursive=True, always_keep_compressed=False,
                     quality_color=80, quality_grayscale=45, max_long_edge=5120,
                     max_height=None, preserve_animated_and_multipage_originals=True,
                     exclude_webp=True, report=lambda done, total, message: None,
                     cancelled=lambda: False):
    """Cancellable folder workflow with per-image outcomes and system-folder policy."""
    if not validate_compression_options(always_keep_compressed, preserve_animated_and_multipage_originals):
        raise ValueError('Preserve originals and always keep compressed images cannot be combined')
    if isinstance(target_dirs, (str, Path)):
        target_dirs = (target_dirs,)
    roots = [require_safe_folder(root, recursive=recursive) for root in target_dirs]
    paths = set()
    for root in roots:
        paths.update(path for path in scan_directory(root, recursive=recursive, cancelled=cancelled)
                     if not path.is_symlink() and path.suffix.lower().lstrip('.') in image_file_cls_supported_ext_lst
                     and not (exclude_webp and path.suffix.lower() == '.webp'))
    outcomes = {}
    def compress(path):
        require_safe_folder(path.parent, recursive=False)
        outcomes[path] = compress_image(ImageFile(path),
            always_keep_compressed=always_keep_compressed, img_quality_color=quality_color,
            img_quality_grayscale=quality_grayscale, img_max_long_edge=max_long_edge,
            img_max_height=max_height,
            preserve_animated_and_multipage_originals=preserve_animated_and_multipage_originals)
    result = run_batch(sorted(paths, key=natural_path_key), compress, progress=report, cancelled=cancelled)
    return result, outcomes


def batch_compress_image(
    target_dir: str | Path,
    recursive: bool,
    always_keep_compressed: bool,
    img_quality_color: int,
    img_quality_grayscale: int,
    img_max_long_edge: int | None,
    img_max_height: int | None,
    preserve_animated_and_multipage_originals: bool | None = None,
    exclude_webp: bool = False,
):
    """Stage WebP encodings as dot-prefixed siblings, then retain or replace originals."""
    func_name = "batch_compress_image"
    if preserve_animated_and_multipage_originals is None:
        preserve_animated_and_multipage_originals = not always_keep_compressed
    if not validate_compression_options(
        always_keep_compressed, preserve_animated_and_multipage_originals
    ):
        return False

    try:
        require_safe_folder(target_dir, recursive=recursive)
    except (OSError, ValueError) as error:
        log(Severity.ERROR, "Image compression", str(error))  # log-privacy: a folder the user chose, never session-only content; protected processes withhold error text
        return False

    # --------------------------------------------------------------------------------------------------------------
    # STEP ONE: GATHER LIST OF IMAGE FILES TO CONVERT
    target_dir = directories.Directory(
        Path(target_dir) if isinstance(target_dir, str) else target_dir
    )
    original_img_file_cls_lst: list[ImageFile] = []
    file_lst = [
        files.File(target_dir.path / path.relative_to(target_dir.path.resolve()))
        for path in scan_directory(target_dir.path, recursive=recursive)
        if not path.is_symlink()
    ]

    try:
        for file in file_lst:
            if exclude_webp and file.ext == "webp":
                continue
            if (
                file.ext in image_file_cls_supported_ext_lst
                and not file.file_name.startswith(".")
            ):
                image_file_cls = ImageFile(file.path)
                original_img_file_cls_lst.append(image_file_cls)
    except Exception as error:
        log(Severity.ERROR, "Image compression", f"Could not inspect input: {error}")  # log-privacy: a folder the user chose, never session-only content; protected processes withhold error text
        return False

    for image in original_img_file_cls_lst:
        try:
            compress_image(
                image,
                always_keep_compressed=always_keep_compressed,
                img_quality_color=img_quality_color,
                img_quality_grayscale=img_quality_grayscale,
                img_max_long_edge=img_max_long_edge,
                img_max_height=img_max_height,
                preserve_animated_and_multipage_originals=preserve_animated_and_multipage_originals,
            )
        except Exception as error:
            log(Severity.ERROR, f"services.image_tools.{func_name}", str(error))  # log-privacy: a folder the user chose, never session-only content; protected processes withhold error text
            return False

    log(
        Severity.INFO, "Image Compression", "Images Compression Completed successfully!"
    )
    return True
