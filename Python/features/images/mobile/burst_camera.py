"""Present the native iOS burst camera without retaining a second camera owner."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"
from services.mobile_sizes import BUTTON_HEIGHT


def available(app):
    from services.mobile_features import enabled
    return enabled(app.preferences, 'images') and type(app.main_window._impl).__module__.startswith('toga_iOS.')


def present(app):
    if not app.require_feature('images'):
        return
    from rubicon.objc import ObjCClass, ObjCInstance, Block, objc_id
    from ctypes import c_bool, c_double
    controller = ObjCClass('LGBurstCameraController').alloc().init()
    controller.cameraKey = app.preferences.values['burst_camera']
    controller.framesPerSecond = float(app.preferences.values['burst_photos_per_second'])
    def save(camera, rate):
        try:
            save_camera_preferences(app, str(ObjCInstance(camera)), str(int(rate)))
            return True
        except (OSError, ValueError):
            return False
    # Retain the Python callback for the lifetime of the modal viewer.
    app._burst_camera_callback = Block(save, c_bool, objc_id, c_double)
    controller.savePreferences = app._burst_camera_callback
    controller.modalPresentationStyle = 0  # Full screen; Done controls capture teardown.
    host = app.main_window._impl.native.rootViewController
    while host.presentedViewController:
        host = host.presentedViewController
    host.presentViewController(controller, animated=True, completion=None)


CAMERAS = {
    'rear_wide': 'Rear main (1×)',
    'rear_ultra_wide': 'Rear ultra wide (0.5×)',
    'rear_telephoto': 'Rear telephoto',
    'front': 'Front',
}
RATES = tuple(str(rate) for rate in range(1, 31))
DEFAULTS = {'burst_camera': 'rear_wide', 'burst_photos_per_second': '8'}


def validate_preferences(values):
    if values['burst_camera'] not in CAMERAS:
        raise ValueError('Choose a supported burst camera.')
    if values['burst_photos_per_second'] not in RATES:
        raise ValueError('Choose 1–30 pictures per second.')


def available_cameras():
    from rubicon.objc import ObjCClass
    return [str(key) for key in ObjCClass('LGBurstCameraController').availableCameraKeys()]


def save_camera_preferences(app, camera, rate):
    # Store only what changed: the other value keeps following its default.
    changes = {key: value for key, value in (('burst_camera', camera), ('burst_photos_per_second', rate))
               if value != app.preferences.values[key]}
    if changes:
        app.preferences.save(**changes)
    controls = getattr(app, '_burst_preference_controls', None)
    if controls is None:
        return
    choice, speed, labels, status = controls
    app._burst_preference_refresh = True
    try:
        if camera not in labels:
            labels[camera] = CAMERAS[camera]
            choice.items = list(labels.values())
        choice.value = labels[camera]
        speed.value = rate
    finally:
        app._burst_preference_refresh = False
    status.text = 'Camera preferences saved.'


def settings_controls(app, box):
    import toga
    from toga.style import Pack
    from commonUtils.ui.native.forms import FittedLabel as SettingsLabel
    keys = [key for key in available_cameras() if key in CAMERAS]
    saved = app.preferences.values['burst_camera']
    labels = {key: CAMERAS[key] for key in keys}
    if saved not in labels:
        labels[saved] = CAMERAS[saved] + ' (unavailable)'
    camera = toga.Selection(items=list(labels.values()), value=labels[saved], style=Pack(height=BUTTON_HEIGHT))
    rate = toga.Selection(items=RATES, value=app.preferences.values['burst_photos_per_second'], style=Pack(height=BUTTON_HEIGHT))
    status = SettingsLabel('Saved automatically. Shared with the controls in Burst camera.', style=Pack(font_size=12))
    box.add(toga.Label('Camera'))
    box.add(camera)
    box.add(toga.Label('Pictures per second'))
    box.add(rate)
    box.add(SettingsLabel('The first photo starts on press. This is the requested rate; camera processing and Photos saving may limit the actual rate.', style=Pack(font_size=12)))
    box.add(status)

    def save(widget, **kwargs):
        if getattr(app, '_burst_preference_refresh', False):
            return
        try:
            save_camera_preferences(app, next(key for key, label in labels.items() if label == camera.value), rate.value)
            status.text = 'Camera preferences saved.'
        except (OSError, ValueError) as error:
            status.text = str(error)

    app._burst_preference_controls = camera, rate, labels, status
    camera.on_change = rate.on_change = save
    # The Settings row lays out ↶ beside each choice, titled by its label.
    from commonUtils.ui.native.preference_reset import bind_preference
    failed = lambda error: setattr(status, 'text', str(error))
    bind_preference(camera, app.preferences, 'burst_camera', on_error=failed,
                    value=lambda default: labels.get(default, CAMERAS[default]))
    bind_preference(rate, app.preferences, 'burst_photos_per_second', on_error=failed)
    return camera, rate, status
