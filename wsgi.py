# ========================================================================
#   About This File
# ========================================================================

"""
Gunicorn entry point for Treks and the City.

Kept separate from app.py so the production server imports a plain
application object without triggering the development run block.
"""



# ========================================================================
#   Imports
# ========================================================================

# Local
from app import create_app



# ========================================================================
#   Create the App
# ========================================================================

application = create_app()
app         = application