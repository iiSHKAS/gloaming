"""Which drawing each on-screen pad layout uses."""
from . import pad_art_ps5, pad_art_tarantula, pad_art_xbox

ARTS = {"xbox": pad_art_xbox, "playstation": pad_art_ps5, "tarantula": pad_art_tarantula}
LAYOUTS = tuple(ARTS)


def normalize(layout) -> str:
    return layout if layout in ARTS else "xbox"


def get(layout):
    return ARTS[normalize(layout)]
