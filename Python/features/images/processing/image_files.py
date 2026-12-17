"""Compatibility imports for the original image processing entry points."""

from commonUtils.formats.image_conversion import ImageFile as ImageFile
from services.image_tools import (
    batch_compress_image as batch_compress_image,
    compress_image as compress_image,
    default_path_to_convert_img as default_path_to_convert_img,
    image_file_cls_supported_ext_lst as image_file_cls_supported_ext_lst,
    validate_compression_options as validate_compression_options,
)
