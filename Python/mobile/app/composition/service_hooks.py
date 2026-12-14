"""Mobile objects the shell provides to services (``services.mobile_host``).

``mobile/__init__.py`` installs these whenever the mobile package loads, so a
service never imports the shell. Each resolver imports its object only when a
service asks for it.
"""



def _file_source():
    from mobile.documents.sources import file_source
    return file_source


def _show_folder_location():
    from mobile.documents.sources import show_folder_location
    return show_folder_location


def _workspace_session():
    from mobile.documents.workspace import Session
    return Session




def _refresh_browsers():
    from mobile.documents.completion import refresh_browsers
    return refresh_browsers


def _refresh_cards():
    from mobile.documents.completion import refresh_cards
    return refresh_cards


def _local_image_bridge():
    from mobile.files.browser_preview import local_image_bridge
    return local_image_bridge



def _install_editor_accessory_policy():
    from mobile.ui.keyboard import install_editor_accessory_policy
    return install_editor_accessory_policy


def _paint_webview_background():
    from mobile.ui.appearance.surfaces import paint_webview_background
    return paint_webview_background


def _incoming_read_json():
    from mobile.system.incoming_files import _read_json
    return _read_json


def _incoming_valid_name():
    from mobile.system.incoming_files import valid_name
    return valid_name


SERVICE_OBJECTS = {
    'file_source': _file_source,
    'show_folder_location': _show_folder_location,
    'workspace_session': _workspace_session,
    'refresh_browsers': _refresh_browsers,
    'refresh_cards': _refresh_cards,
    'local_image_bridge': _local_image_bridge,
    'install_editor_accessory_policy': _install_editor_accessory_policy,
    'paint_webview_background': _paint_webview_background,
    'incoming_read_json': _incoming_read_json,
    'incoming_valid_name': _incoming_valid_name,
}


def install_service_hooks():
    from services.mobile_host import provide
    for name, resolver in SERVICE_OBJECTS.items():
        provide(name, resolver)
