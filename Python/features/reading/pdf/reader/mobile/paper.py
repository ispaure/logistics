"""Mobile PDF paper appearance: Follow system, Light or Dark for every PDF."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

TITLE = 'Paper appearance'


async def choose_paper_appearance(owner):
    """Ask for System, Light or Dark and apply it to every open PDF and board."""
    from services.documents.paper_appearance import CHOICES, LABELS, mobile_appearance, save_mobile_appearance
    from services.mobile_prompts import Action, ChoicePrompt, Role, choose, message
    app = getattr(owner, 'app', owner)
    current = mobile_appearance(app.preferences, 'pdf')
    actions = [Action(value, ('✓ ' if value == current else '') + LABELS[value]) for value in CHOICES]
    actions.append(Action('cancel', 'Cancel', Role.CANCEL))
    selected = await choose(app.main_window, ChoicePrompt(
        TITLE, 'Pages of every PDF use this paper. Follow system matches the app’s light or dark appearance.',
        actions, list_items=True, preferred=current))
    if selected not in CHOICES or selected == current:
        return False
    try:
        save_mobile_appearance(app.preferences, 'pdf', selected)
    except (OSError, ValueError) as error:
        await message(app.main_window, TITLE, str(error), severity='error')
        return False
    # PDF thumbnails in Files, Favourites and Recent use the same paper.
    from features.notebooks.documents.mobile.workspace import refresh_notebook_previews
    refresh_notebook_previews(app)
    return True
