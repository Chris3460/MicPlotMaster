"""
All the wording for the spreadsheet (CSV) import / export commands, in ONE place.

To reword anything, change it here: the File menu, the two Export buttons, the dialog
titles, the tooltips and the error messages all read from this file.
"""

ELLIPSIS = "\u2026"          # the "..." shown after a command that opens a dialog

# --------------------------------------------------------------------------
# Scenes  (scene names + pages across the top, one row per character, an X
#          where that character is in that scene)
# --------------------------------------------------------------------------
MENU_IMPORT_SCENES = "Import Scenes" + ELLIPSIS
BUTTON_EXPORT_SCENES = "Export Scenes" + ELLIPSIS

DIALOG_IMPORT_SCENES = "Import Scenes"
DIALOG_EXPORT_SCENES = "Export Scenes"
DEFAULT_FILE_SCENES = "Scenes.csv"

TIP_IMPORT_SCENES = (
    "Replace all scenes and characters with a spreadsheet (CSV): scene names and "
    "pages across the top, one row per character, an X in every scene they appear in."
)
TIP_EXPORT_SCENES = (
    "Save your scenes, and which characters are in each, as a spreadsheet (CSV).\n"
    "Fill it in with Excel, then bring it back with File > Import Scenes."
)
CONFIRM_IMPORT_SCENES = (
    "Importing scenes replaces ALL of the current scenes and characters with the ones "
    "in the file.\n\n"
    "  - Casting is kept for characters whose names match.\n"
    "  - DCAs are kept for scenes whose names match.\n"
    "  - The mic plan is cleared.\n\n"
    "You can undo this with Ctrl+Z.\n\nContinue?"
)

# --------------------------------------------------------------------------
# Cast list  (one row per character, with the actor's name next to it)
# --------------------------------------------------------------------------
MENU_IMPORT_CAST = "Import Cast List" + ELLIPSIS
BUTTON_EXPORT_CAST = "Export Cast List" + ELLIPSIS

DIALOG_IMPORT_CAST = "Import Cast List"
DIALOG_EXPORT_CAST = "Export Cast List"
DEFAULT_FILE_CAST = "Cast List.csv"

TIP_IMPORT_CAST = (
    "Replace the casting with a spreadsheet (CSV): one row per character, "
    "with the actor's name next to it."
)
TIP_EXPORT_CAST = (
    "Save each character and the actor playing them as a spreadsheet (CSV).\n"
    "Fill it in with Excel, then bring it back with File > Import Cast List.\n"
    "Actor names must match exactly."
)
CONFIRM_IMPORT_CAST = (
    "Importing a cast list replaces the current casting (who plays which character) "
    "and the list of actors with the ones in the file.\n\n"
    "  - Characters in the file that aren't in the show yet are added.\n"
    "  - The mic plan is cleared.\n\n"
    "You can undo this with Ctrl+Z.\n\nContinue?"
)

# --------------------------------------------------------------------------
# Shared
# --------------------------------------------------------------------------
CSV_FILTER = "CSV Files (*.csv)"
DIALOG_IMPORT_ERROR = "Import Error"

# The importer's own error messages name its files; these are shown to you instead.
ERROR_NAME_SCENES = "The scenes file"
ERROR_NAME_CAST = "The cast list file"
