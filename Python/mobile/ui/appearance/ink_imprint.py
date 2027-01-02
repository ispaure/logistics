"""Capture bounded, ink-only residue for one live window transition."""

from functools import lru_cache

from services.skins import paper


def dimensions(width, height):
    scale = min(1., paper.IMPRINT_MAX_EDGE / max(1, width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def apple_residue(root, dark):
    from rubicon.objc import Block, CGRect, CGSize, ObjCClass, objc_id
    from commonUtils.ui.native.keyboard import native_value
    from services.skins.apple import _core_image

    size = root.bounds.size
    if min(size.width, size.height) <= 0:
        return None
    width, height = dimensions(size.width, size.height)
    fmt = ObjCClass('UIGraphicsImageRendererFormat').defaultFormat()
    fmt.scale = 1
    fmt.opaque = True
    renderer = ObjCClass('UIGraphicsImageRenderer').alloc().initWithSize(CGSize(width, height), format=fmt)

    def draw(_):
        root.drawViewHierarchyInRect(CGRect((0, 0), (width, height)), afterScreenUpdates=False)

    source = renderer.imageWithActions(Block(draw, None, objc_id))
    native = native_value(source.CGImage) if source is not None else None
    if not native:
        return None
    image_class, filter_class, context = _core_image()
    image = image_class.imageWithCGImage(native)
    matrix = filter_class.filterWithName('CIColorMatrix')
    if matrix is None:
        return None
    vector = ObjCClass('CIVector').vectorWithX
    tint, alpha, bias = paper.imprint_matrix(dark)
    matrix.setValue(image, forKey='inputImage')
    zero = vector(0., Y=0., Z=0., W=0.)
    for channel in ('R', 'G', 'B'):
        matrix.setValue(zero, forKey=f'input{channel}Vector')
    matrix.setValue(vector(alpha[0], Y=alpha[1], Z=alpha[2], W=0.), forKey='inputAVector')
    matrix.setValue(vector(tint, Y=tint, Z=tint, W=bias), forKey='inputBiasVector')
    result = native_value(matrix.outputImage)
    return _apple_bitmap(context, result, native_value(image.extent)) if result is not None else None


def _apple_bitmap(context, image, bounds):
    from ctypes import c_void_p
    from rubicon.objc import ObjCClass
    from services.documents.raster.mobile.portable import apple_graphics

    cg_image = context.createCGImage(image, fromRect=bounds)
    if not cg_image:
        return None
    _, release, _ = apple_graphics()
    try:
        return ObjCClass('UIImage').imageWithCGImage(cg_image)
    finally:
        release(c_void_p(cg_image) if isinstance(cg_image, int) else cg_image)


@lru_cache(maxsize=1)
def apple_change_kernel():
    from rubicon.objc import ObjCClass

    threshold = paper.INK_CHANGE_THRESHOLD / 255
    return ObjCClass('CIColorKernel').kernelWithString_(f"""
        kernel vec4 inkChange(__sample before, __sample after) {{
            float strength = clamp((before.a - after.a - {threshold:.8f}) * 1.18, 0.0, 1.0);
            return vec4(before.rgb * (strength / max(before.a, 0.001)), strength);
        }}
    """)


def apple_outgoing(before, after):
    from commonUtils.ui.native.keyboard import native_value
    from services.skins.apple import _core_image

    if (before.size.width, before.size.height) != (after.size.width, after.size.height):
        return None
    image_class, _, context = _core_image()
    first = image_class.imageWithCGImage(native_value(before.CGImage))
    second = image_class.imageWithCGImage(native_value(after.CGImage))
    operation = apple_change_kernel()
    if operation is None:
        return None
    bounds = native_value(first.extent)
    result = operation.applyWithExtent(bounds, arguments=[first, second])
    return _apple_bitmap(context, result, bounds) if result is not None else None


def android_residue(root, dark):
    from android.graphics import Bitmap, Canvas, ColorMatrix, ColorMatrixColorFilter, Paint

    width, height = root.getWidth(), root.getHeight()
    if min(width, height) <= 0:
        return None
    small_width, small_height = dimensions(width, height)
    frame = Bitmap.createBitmap(small_width, small_height, Bitmap.Config.ARGB_8888)
    try:
        canvas = Canvas(frame)
        canvas.scale(small_width / width, small_height / height)
        root.draw(canvas)
        residue = Bitmap.createBitmap(small_width, small_height, Bitmap.Config.ARGB_8888)
        tint, alpha, bias = paper.imprint_matrix(dark)
        color = tint * 255
        matrix = ColorMatrix([0., 0., 0., 0., color] * 3 + [*alpha, 0., bias * 255])
        paint = Paint()
        paint.setColorFilter(ColorMatrixColorFilter(matrix))
        Canvas(residue).drawBitmap(frame, 0., 0., paint)
        return residue
    finally:
        frame.recycle()


def android_outgoing(before, after):
    from java import jclass

    ink = jclass('io.github.ispaure.logisticsmobile.PaperInk')
    return ink.change(before, after, paper.INK_CHANGE_THRESHOLD)
