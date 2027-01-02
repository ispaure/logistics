"""Connect the selected skin to Qt palettes and control states."""

from PySide6.QtWidgets import QApplication

from services.skins import high_contrast, media


def _high_contrast(configured, dark):
    from commonUtils.ui.appearance.theme import ThemeColors

    colors = high_contrast.colors(media.current().profile, dark)
    palette = ThemeColors(window=colors['window'], surface=colors['surface'], alternate=colors['alternate'],
                          text=colors['text'], muted=colors['muted'], border=colors['control_border'],
                          accent=colors['accent'], selected_text=colors['on_selection'], hover=colors['hover'],
                          selection_background=colors['selection'])
    return palette, _CONTROLS


def apply():
    app = QApplication.instance()
    controller = getattr(app, '_commonutils_theme', None)
    if controller is None:
        return
    profile = media.current().profile
    controller.set_variant(_high_contrast if profile.high_contrast else None)
    from .skin_refresh import configure
    configure(app, profile)


_CONTROLS = '''
    QToolTip, QMenu { border: 2px solid palette(mid); border-radius: 6px; }
    QAbstractItemView[paperOutline="true"] {
        background: palette(window); border: 1px solid palette(mid); border-radius: 5px;
    }
    QWidget#logisticsBrowser QTreeView, QWidget#logisticsBrowser QListView {
        background: palette(window); border: 1px solid palette(mid); border-radius: 5px;
    }
    QAbstractItemView::item:selected, QToolButton:checked, QTabBar::tab:selected,
    QTabBar[segmented="true"]::tab:selected {
        background: palette(highlight); color: palette(highlighted-text);
    }
    QHeaderView::section { border-bottom: 2px solid palette(mid); }
    QPushButton:default { background: palette(highlight); color: palette(highlighted-text); font-weight: 600; }
    QPushButton:flat:focus, QToolButton:focus, QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
    QComboBox:focus, QAbstractSpinBox:focus, QPushButton:focus, QGroupBox:focus,
    QCheckBox:focus, QRadioButton:focus, QSlider:focus, QTabBar::tab:focus,
    QAbstractItemView::item:focus { border: 2px solid palette(link); }
    QComboBox QLineEdit:focus, QAbstractSpinBox QLineEdit:focus { border: none; }
    QCheckBox::indicator, QRadioButton::indicator {
        width: 13px; height: 13px; border: 1px solid palette(mid); background: palette(window);
    }
    QCheckBox::indicator { border-radius: 2px; }
    QRadioButton::indicator { border-radius: 7px; }
    QCheckBox::indicator:checked, QRadioButton::indicator:checked {
        background: palette(highlight);
    }
    QCheckBox::indicator:indeterminate {
        background: palette(mid);
    }
    QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {
        border-color: palette(placeholder-text);
    }
    QProgressBar { border: 1px solid palette(mid); background: palette(alternate-base); border-radius: 3px; }
    QProgressBar::chunk { background: palette(link); border-radius: 2px; }
    QSlider::groove:horizontal, QSlider::groove:vertical {
        background: palette(alternate-base); border: 1px solid palette(mid); border-radius: 3px;
    }
    QSlider::groove:horizontal { height: 5px; }
    QSlider::groove:vertical { width: 5px; }
    QSlider::handle:horizontal, QSlider::handle:vertical {
        background: palette(highlight); border: 1px solid palette(highlighted-text); border-radius: 4px;
    }
    QSlider::handle:horizontal { width: 15px; margin: -5px 0; }
    QSlider::handle:vertical { height: 15px; margin: 0 -5px; }
    QSlider::handle:hover, QSlider::handle:pressed { background: palette(link); }
    QScrollBar { background: palette(alternate-base); }
    QScrollBar:vertical { width: 12px; margin: 0; }
    QScrollBar:horizontal { height: 12px; margin: 0; }
    QScrollBar::handle { background: palette(mid); border: 2px solid palette(alternate-base);
                         border-radius: 4px; min-height: 24px; min-width: 24px; }
    QScrollBar::handle:hover, QScrollBar::handle:pressed { background: palette(link); }
    QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
    QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
    QSplitter::handle { background: palette(mid); }
    QSplitter::handle:horizontal { width: 2px; }
    QSplitter::handle:vertical { height: 2px; }
'''
