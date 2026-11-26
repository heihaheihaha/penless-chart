"""Read-only TTF assets distributed with the pinned version of Penpad."""
from pathlib import Path


PRESETS = {
    'caveat': ('Caveat', 'Caveat.ttf', 2.8, 'OFL-1.1', 'caveat-OFL.txt'),
    'handlee': ('Handlee', 'Handlee-Regular.ttf', 2.8, 'OFL-1.1', 'handlee-OFL.txt'),
    'mynerve': ('Mynerve', 'Mynerve-Regular.ttf', 2.8, 'OFL-1.1', 'mynerve-OFL.txt'),
    'gochi-hand': ('Gochi Hand', 'GochiHand-Regular.ttf', 2.8, 'OFL-1.1', 'gochihand-OFL.txt'),
    'walter-turncoat': ('Walter Turncoat', 'WalterTurncoat-Regular.ttf', 2.8, 'Apache-2.0', 'walterturncoat-LICENSE.txt'),
    'bad-script': ('Bad Script', 'BadScript-Regular.ttf', 2.0, 'OFL-1.1', 'badscript-OFL.txt'),
    'cedarville': ('Cedarville Cursive', 'Cedarville-Cursive.ttf', 1.8, 'OFL-1.1', 'cedarvillecursive-OFL.txt'),
}
DEFAULT_PRESET = 'caveat'


def path(key):
    from penpad.fonts import FONT_DIR

    if not isinstance(key, str) or key not in PRESETS:
        raise ValueError('请选择有效的字体')
    return Path(FONT_DIR) / PRESETS[key][1]


def listing():
    try:
        return [{'key': key, 'family': family, 'x_height_mm': height, 'license': license_id}
                for key, (family, _, height, license_id, _) in PRESETS.items() if path(key).is_file()]
    except ImportError:
        return []
