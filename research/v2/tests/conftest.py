import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
RESEARCH = os.path.dirname(os.path.dirname(HERE))
if RESEARCH not in sys.path:
    sys.path.insert(0, RESEARCH)
