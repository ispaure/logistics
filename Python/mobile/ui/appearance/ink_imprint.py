"""Capture bounded, ink-only residue for one live window transition."""

from services.skins import paper


def dimensions(width, height):
    scale = min(1., paper.IMPRINT_MAX_EDGE / max(1, width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def apple_residue(root, dark):
    from ctypes import c_void_p
    from rubicon.objc import Block, CGRect, CGSize, ObjCClass, objc_id
    from commonUtils.ui.native.keyboard import native_value
    from services.documents.raster.mobile.portable import apple_graphics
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
    if result is None:
        return None
    cg_image = context.createCGImage(result, fromRect=native_value(image.extent))
    if not cg_image:
        return None
    _, release, _ = apple_graphics()
    try:
        return ObjCClass('UIImage').imageWithCGImage(cg_image)
    finally:
        release(c_void_p(cg_image) if isinstance(cg_image, int) else cg_image)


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
