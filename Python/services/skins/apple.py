"""Core Image presentation for native Apple still images."""

from functools import lru_cache


@lru_cache(maxsize=1)
def _core_image():
    from rubicon.objc import ObjCClass
    from rubicon.objc.runtime import load_library

    load_library('CoreImage')
    return ObjCClass('CIImage'), ObjCClass('CIFilter'), ObjCClass('CIContext').contextWithOptions(None)


def render(source, treatment):
    from ctypes import c_void_p
    from commonUtils.ui.native.keyboard import native_value
    from services.documents.raster.mobile.portable import apple_graphics
    from toga import Image
    from toga_iOS.libs import UIImage

    native = source._impl.native
    cg_image = native_value(native.CGImage)
    if not cg_image:
        return source
    image_cls, filter_cls, context = _core_image()
    image = image_cls.imageWithCGImage(cg_image)

    def step(name, **inputs):
        operation = filter_cls.filterWithName(name)
        if operation is None:
            return image
        operation.setValue(image, forKey='inputImage')
        for key, value in inputs.items():
            operation.setValue(value, forKey=key)
        return native_value(operation.outputImage) or image

    extent = native_value(image.extent)
    maximum = max(extent.size.width, extent.size.height)
    if maximum > 2560:
        image = step('CILanczosScaleTransform', inputScale=2560 / maximum, inputAspectRatio=1.0)
    image = step('CIColorControls', inputSaturation=treatment.saturation, inputContrast=treatment.contrast,
                 inputBrightness=.018 if treatment.paper else 0)
    if treatment.paper:
        from rubicon.objc import ObjCClass
        vector = ObjCClass('CIVector').vectorWithX
        image = step('CIColorMatrix',
                     inputRVector=vector(.88, Y=0., Z=0., W=0.),
                     inputGVector=vector(0., Y=.86, Z=0., W=0.),
                     inputBVector=vector(0., Y=0., Z=.83, W=0.),
                     inputBiasVector=vector(.06, Y=.065, Z=.06, W=0.))
        image = step('CIDither', inputIntensity=.24)
    if treatment.opacity < 1:
        from rubicon.objc import ObjCClass
        alpha = ObjCClass('CIVector').vectorWithX(0., Y=0., Z=0., W=treatment.opacity)
        image = step('CIColorMatrix', inputAVector=alpha)
    result = context.createCGImage(image, fromRect=native_value(image.extent))
    if not result:
        return source
    _, release, _ = apple_graphics()
    try:
        rendered = UIImage.imageWithCGImage(result, scale=float(native_value(native.scale)),
                                            orientation=int(native_value(native.imageOrientation)))
        return Image(src=rendered) if rendered is not None else source
    finally:
        release(c_void_p(result) if isinstance(result, int) else result)
