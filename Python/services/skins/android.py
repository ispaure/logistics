"""Optional Android compositor for native media views."""

from functools import lru_cache

from .media import DEFAULT


_SHADER = '''
uniform shader source;
uniform float saturation, contrast, opacity, paper;

half4 main(float2 position) {
    half4 pixel = source.eval(position);
    half3 rgb = pixel.rgb / max(pixel.a, half(0.001));
    half luma = dot(rgb, half3(0.299, 0.587, 0.114));
    rgb = clamp((mix(half3(luma), rgb, saturation) - 0.5) * contrast + 0.5, 0.0, 1.0);
    if (paper > 0.5) {
        float2 grid = mod(floor(position), 4.0);
        float2 parity = mod(grid, 2.0);
        half dither = half((mod(parity.x + parity.y, 2.0) * 8.0 + parity.y * 4.0
                         + mod(floor(grid.x / 2.0) + floor(grid.y / 2.0), 2.0) * 2.0
                         + floor(grid.y / 2.0) - 8.0) / 255.0);
        half3 levels = floor(clamp(rgb + dither, 0.0, 1.0) * 21.0 + 0.5) / 21.0;
        rgb = mix(rgb, half3(0.086, 0.094, 0.082) + levels * half3(0.816, 0.8, 0.777), 0.78);
    }
    half alpha = pixel.a * opacity;
    return half4(rgb * alpha, alpha);
}
'''


@lru_cache(maxsize=16)
def _effect(treatment):
    from android.graphics import RenderEffect, RuntimeShader
    from java.lang import IllegalArgumentException

    try:
        shader = RuntimeShader(_SHADER)
        for name in ('saturation', 'contrast', 'opacity', 'paper'):
            shader.setFloatUniform(name, float(getattr(treatment, name)))
        return RenderEffect.createRuntimeShaderEffect(shader, 'source')
    except IllegalArgumentException:
        return None


def apply(view, treatment):
    """Return whether the bitmap can be presented directly by Android."""
    from android.graphics import ColorMatrix, ColorMatrixColorFilter
    from android.os import Build

    if treatment == DEFAULT:
        if Build.VERSION.SDK_INT >= 33:
            view.setRenderEffect(None)
        view.clearColorFilter()
        view.setImageAlpha(255)
        return True
    if Build.VERSION.SDK_INT >= 33:
        effect = _effect(treatment)
        view.setRenderEffect(effect)
        if effect is not None:
            view.clearColorFilter()
            view.setImageAlpha(255)
            return True
    colors = ColorMatrix()
    colors.setSaturation(treatment.saturation)
    value = treatment.contrast
    offset = 128 * (1 - value)
    contrast = ColorMatrix([value, 0., 0., 0., offset, 0., value, 0., 0., offset,
                            0., 0., value, 0., offset, 0., 0., 0., 1., 0.])
    colors.postConcat(contrast)
    view.setColorFilter(ColorMatrixColorFilter(colors))
    view.setImageAlpha(round(treatment.opacity * 255))
    return False  # Color matrix fallback also presents the original bitmap.
