# ========================================================================
#   About This File
# ========================================================================

"""
Gunicorn entry point for Treks and the City.

Kept separate from app.py so the production server imports a plain
application object without triggering the development run block.
"""



from app import create_app

application = create_app()
app         = application