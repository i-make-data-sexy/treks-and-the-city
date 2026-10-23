# ========================================================================
#   About This File
# ========================================================================

"""
Gunicorn entry point for Treks and the City.

Kept separate from app.py so the production server imports a plain
application object without triggering the development run block.
Reuses the app app.py already built, rather than building a second
one, so each gunicorn worker boots once.
"""



# ========================================================================
#   Imports
# ========================================================================

# Local
from app import app



# ========================================================================
#   Create the App
# ========================================================================

application = app