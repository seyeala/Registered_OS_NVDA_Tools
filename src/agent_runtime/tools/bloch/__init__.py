"""Waves in periodic crystals by finite elements (ADR-0020): 2D or 3D, elastic solids and fluids.

``phononic.py`` runs this package with an outside Python, as ``python -m bloch CASE.json FOLDER``.
It needs numpy, scipy, gmsh and matplotlib, which the runtime itself does not have.

- ``mesh``: one cell of the crystal, with the same nodes on opposite sides
- ``waves``: the equations, the phase shift, and the frequencies and modes of one wave vector
- ``crystal``: all wave vectors, the gaps and the checks
- ``pictures``: the files
"""
