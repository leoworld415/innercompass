"""Empty on purpose.

In desktop dev the root ``main.py`` puts this folder on ``sys.path`` before
importing, so modules in here (``database``, ``models``, ``views``, …) are
imported as top-level names — exactly the environment ``flet build`` creates
on Android / iOS.
"""
