"""Color composition engine (70% tinted base / 25% secondary / 5% primary) for Prisma deliverables."""

import re

HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}')
TONES = ('dark', 'light')
FONTS = ('sans', 'serif')
DEFAULT_PRESET = 'nocturne'

FONT_SANS = '"Source Han Sans SC","Noto Sans SC","PingFang SC","Hiragino Sans GB","Yu Gothic UI","Microsoft YaHei",system-ui,sans-serif'
FONT_SERIF = '"Source Han Serif SC","Noto Serif SC","Songti SC","STSong","Hiragino Mincho ProN","Yu Mincho",Georgia,serif'

# Curated genre starting points; works may override tone, font, primary, or secondary freely.
PRESETS = {
    'nocturne':  {'tone': 'dark',  'font': 'sans',  'primary': '#e2c799', 'secondary': '#4e6282', 'label': '影院夜幕'},
    'sakura':    {'tone': 'light', 'font': 'sans',  'primary': '#c4536e', 'secondary': '#5b82a8', 'label': '明朗校园'},
    'ivory':     {'tone': 'light', 'font': 'serif', 'primary': '#236658', 'secondary': '#a87b4f', 'label': '文库暖纸'},
    'cyber':     {'tone': 'dark',  'font': 'sans',  'primary': '#5ce1e6', 'secondary': '#e05a98', 'label': '雨夜霓虹'},
    'crimson':   {'tone': 'dark',  'font': 'serif', 'primary': '#dc5462', 'secondary': '#6d5f8d', 'label': '绯红悬疑'},
    'vermilion': {'tone': 'light', 'font': 'serif', 'primary': '#b93b32', 'secondary': '#4d6458', 'label': '和风朱墨'},
    'forest':    {'tone': 'dark',  'font': 'serif', 'primary': '#9cd08c', 'secondary': '#478487', 'label': '秘境森绿'},
    'ocean':     {'tone': 'dark',  'font': 'sans',  'primary': '#7ec8e3', 'secondary': '#3c6e91', 'label': '夏海晴岚'},
}


def validate_palette(spec, context='palette'):
    if not isinstance(spec, dict):
        raise ValueError(f'expected {context} object')
    unknown = spec.keys() - {'preset', 'tone', 'font', 'primary', 'secondary'}
    if unknown:
        raise ValueError(f'invalid {context} keys: {sorted(unknown)}')
    if 'preset' in spec:
        preset = spec['preset']
        if not isinstance(preset, str) or preset not in PRESETS:
            raise ValueError(f'unknown {context} preset: expected one of {sorted(PRESETS)}')
    if 'tone' in spec:
        tone = spec['tone']
        if not isinstance(tone, str) or tone not in TONES:
            raise ValueError(f'invalid {context} tone: expected dark or light')
    if 'font' in spec:
        font = spec['font']
        if not isinstance(font, str) or font not in FONTS:
            raise ValueError(f'invalid {context} font: expected sans or serif')
    for key in ('primary', 'secondary'):
        if key in spec:
            val = spec[key]
            if not isinstance(val, str) or not HEX_COLOR.fullmatch(val):
                raise ValueError(f'expected {context} {key} hex color #RRGGBB')
    return spec


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    v = value.lstrip('#')
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return '#{:02x}{:02x}{:02x}'.format(*(max(0, min(255, int(round(c)))) for c in rgb))


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], weight: float) -> tuple[int, int, int]:
    w = max(0.0, min(1.0, weight))
    return tuple(a[i] * (1.0 - w) + b[i] * w for i in range(3))


def _rgba(rgb: tuple[int, int, int], alpha: float) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb)
    return f'rgba({r},{g},{b},{alpha:.2f})'


def _hex_alpha(rgb: tuple[int, int, int], alpha: float) -> str:
    a = max(0, min(255, int(round(alpha * 255))))
    return f'{_rgb_to_hex(rgb)}{a:02x}'


def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c):
        s = c / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = map(channel, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def resolve_palette(config=None) -> dict:
    """Resolve palette tokens from edition/player/project config with safe fallback."""
    raw = {}
    legacy_accent = None
    if isinstance(config, dict):
        if isinstance(config.get('palette'), dict):
            raw.update(config['palette'])
        player = config.get('player')
        if isinstance(player, dict):
            if isinstance(player.get('accent'), str) and HEX_COLOR.fullmatch(player['accent']):
                legacy_accent = player['accent'].lower()
            if isinstance(player.get('palette'), dict):
                raw.update(player['palette'])

    preset_name = raw.get('preset') if raw.get('preset') in PRESETS else DEFAULT_PRESET
    base = PRESETS[preset_name]
    tone = raw.get('tone') if raw.get('tone') in TONES else base['tone']
    font_style = raw.get('font') if raw.get('font') in FONTS else base['font']
    primary = (raw.get('primary') or legacy_accent or base['primary']).lower()
    if not HEX_COLOR.fullmatch(primary):
        primary = base['primary']
    secondary = (raw.get('secondary') or base['secondary']).lower()
    if not HEX_COLOR.fullmatch(secondary):
        secondary = base['secondary']

    pri_rgb = _hex_to_rgb(primary)
    sec_rgb = _hex_to_rgb(secondary)
    on_accent = '#14120e' if _luminance(pri_rgb) > 0.34 else '#ffffff'

    if tone == 'light':
        paper = (246, 244, 239)
        deep = (26, 30, 38)
        bg = _mix(paper, sec_rgb, 0.07)
        bg_glow = _mix((255, 255, 255), sec_rgb, 0.14)
        surf2 = _mix(paper, sec_rgb, 0.04)
        surf3 = _mix((233, 230, 223), sec_rgb, 0.10)
        card = _mix((255, 254, 251), sec_rgb, 0.04)
        inp = _mix((255, 255, 255), sec_rgb, 0.03)
        ink = _mix(deep, sec_rgb, 0.12)
        ink2 = _rgba(ink, 0.76)
        ink3 = _rgba(ink, 0.52)
        line = _rgba(ink, 0.13)
        line_strong = _rgba(ink, 0.24)
        hover_bg = _rgba(ink, 0.06)
        rail_top = _rgba(surf2, 0.88)
        rail_bot = _rgba(bg, 0.78)
        hud_bg = _rgba(surf2, 0.78)
        panel_bg = _rgba(bg, 0.94)
        log_bg = _rgba(bg, 0.86)
        nav_bg = _rgba(surf2, 0.96)
        scrim_base = _mix(paper, sec_rgb, 0.06)
        scrim_1 = _rgba(scrim_base, 0.28)
        scrim_2 = _rgba(scrim_base, 0.64)
        scrim_3 = _rgba(scrim_base, 0.84)
        veil_a = _rgba(bg, 0.24)
        veil_b = _rgba(bg, 0.46)
        top_fade = _rgba(bg, 0.22)
        text_shadow = '0 1px 4px rgba(255,255,255,.92),0 0 14px rgba(255,255,255,.72)'
        title_shadow = '0 2px 16px rgba(255,255,255,.60)'
        mind_ink = _rgb_to_hex(_mix(ink, sec_rgb, 0.36))
        warn = '#c46b1a'
        danger = '#c73e3a'
        p_core = primary
        p_glow = _rgba(sec_rgb, 0.58)
    else:
        obsidian = (9, 11, 16)
        bg = _mix(obsidian, sec_rgb, 0.08)
        bg_glow = _mix((34, 40, 54), sec_rgb, 0.26)
        surf2 = _mix((17, 20, 28), sec_rgb, 0.10)
        surf3 = _mix((27, 31, 43), sec_rgb, 0.14)
        card = _mix((20, 24, 34), sec_rgb, 0.11)
        inp = _mix((10, 12, 18), sec_rgb, 0.07)
        ink = (243, 241, 235)
        ink2 = _rgba(ink, 0.74)
        ink3 = _rgba(ink, 0.48)
        line = 'rgba(255,255,255,.11)'
        line_strong = 'rgba(255,255,255,.22)'
        hover_bg = 'rgba(255,255,255,.08)'
        rail_top = _rgba(surf2, 0.86)
        rail_bot = _rgba(bg, 0.72)
        hud_bg = _rgba(bg, 0.62)
        panel_bg = _rgba(bg, 0.90)
        log_bg = _rgba(bg, 0.80)
        nav_bg = _rgba(surf2, 0.95)
        scrim_base = _mix((8, 10, 15), sec_rgb, 0.11)
        scrim_1 = _rgba(scrim_base, 0.22)
        scrim_2 = _rgba(scrim_base, 0.56)
        scrim_3 = _rgba(scrim_base, 0.78)
        veil_a = _rgba(bg, 0.42)
        veil_b = _rgba(bg, 0.58)
        top_fade = _rgba(bg, 0.30)
        text_shadow = '0 1px 3px rgba(0,0,0,.88),0 2px 14px rgba(0,0,0,.64)'
        title_shadow = '0 4px 24px rgba(0,0,0,.42)'
        mind_ink = _rgb_to_hex(_mix(ink, pri_rgb, 0.24))
        warn = '#f0a45d'
        danger = '#e37362'
        p_core = '#fff8eb'
        p_glow = _rgba(pri_rgb, 0.72)

    return {
        'preset': preset_name,
        'tone': tone,
        'font': font_style,
        'font_story': FONT_SERIF if font_style == 'serif' else FONT_SANS,
        'font_title': FONT_SERIF,
        'primary': primary,
        'secondary': secondary,
        'on_accent': on_accent,
        'bg': _rgb_to_hex(bg),
        'bg_glow': _rgb_to_hex(bg_glow),
        'surface_2': _rgb_to_hex(surf2),
        'surface_3': _rgb_to_hex(surf3),
        'card_bg': _rgba(card, 0.90),
        'card_solid': _rgb_to_hex(card),
        'input_bg': _rgb_to_hex(inp),
        'ink': _rgb_to_hex(ink),
        'ink_2': ink2,
        'ink_3': ink3,
        'mind_ink': mind_ink,
        'accent': primary,
        'accent_soft': _rgba(pri_rgb, 0.16 if tone == 'dark' else 0.13),
        'accent_border': _rgba(pri_rgb, 0.45 if tone == 'dark' else 0.48),
        'secondary_soft': _rgba(sec_rgb, 0.16 if tone == 'dark' else 0.13),
        'secondary_border': _rgba(sec_rgb, 0.42),
        'line': line,
        'line_strong': line_strong,
        'hover_bg': hover_bg,
        'rail_top': rail_top,
        'rail_bot': rail_bot,
        'hud_bg': hud_bg,
        'panel_bg': panel_bg,
        'log_bg': log_bg,
        'nav_bg': nav_bg,
        'scrim_1': scrim_1,
        'scrim_2': scrim_2,
        'scrim_3': scrim_3,
        'veil_a': veil_a,
        'veil_b': veil_b,
        'top_fade': top_fade,
        'text_shadow': text_shadow,
        'title_shadow': title_shadow,
        'particle_core': p_core,
        'particle_glow': p_glow,
        'warn': warn,
        'danger': danger,
        '_rgb': {'bg': bg, 'surf2': surf2, 'card': card, 'ink': ink, 'pri': pri_rgb, 'sec': sec_rgb, 'scrim': scrim_base},
    }


def css_vars(config=None) -> str:
    t = resolve_palette(config)
    pairs = [
        ('--bg', t['bg']), ('--bg-glow', t['bg_glow']),
        ('--surface-2', t['surface_2']), ('--surface-3', t['surface_3']),
        ('--card-bg', t['card_bg']), ('--card-solid', t['card_solid']), ('--input-bg', t['input_bg']),
        ('--ink', t['ink']), ('--ink-2', t['ink_2']), ('--ink-3', t['ink_3']), ('--mind-ink', t['mind_ink']),
        ('--accent', t['accent']), ('--on-accent', t['on_accent']),
        ('--accent-soft', t['accent_soft']), ('--accent-border', t['accent_border']),
        ('--secondary', t['secondary']), ('--secondary-soft', t['secondary_soft']),
        ('--secondary-border', t['secondary_border']),
        ('--line', t['line']), ('--line-strong', t['line_strong']), ('--hover-bg', t['hover_bg']),
        ('--rail-top', t['rail_top']), ('--rail-bot', t['rail_bot']), ('--hud-bg', t['hud_bg']),
        ('--panel-bg', t['panel_bg']), ('--log-bg', t['log_bg']), ('--nav-bg', t['nav_bg']),
        ('--scrim-1', t['scrim_1']), ('--scrim-2', t['scrim_2']), ('--scrim-3', t['scrim_3']),
        ('--veil-a', t['veil_a']), ('--veil-b', t['veil_b']), ('--top-fade', t['top_fade']),
        ('--text-shadow', t['text_shadow']), ('--title-shadow', t['title_shadow']),
        ('--particle-core', t['particle_core']), ('--particle-glow', t['particle_glow']),
        ('--font-story', t['font_story']), ('--font-title', t['font_title']),
        ('--warn', t['warn']), ('--danger', t['danger']),
    ]
    body = ';'.join(f'{k}:{v}' for k, v in pairs)
    return f':root{{{body}}}'


def renpy_tokens(config=None) -> dict[str, str]:
    t = resolve_palette(config)
    rgb = t['_rgb']
    light = t['tone'] == 'light'
    return {
        'TONE': t['tone'],
        'ACCENT': t['accent'],
        'ON_ACCENT': t['on_accent'],
        'SECONDARY': t['secondary'],
        'INK': t['ink'],
        'INK_DIM': _rgb_to_hex(_mix(rgb['ink'], rgb['bg'], 0.28)),
        'INK_MUTED': _rgb_to_hex(_mix(rgb['ink'], rgb['bg'], 0.52)),
        'BG': t['bg'],
        'SURFACE_SOLID': t['surface_2'],
        'CARD': t['card_solid'],
        'CARD_HOVER': _rgb_to_hex(_mix(rgb['card'], rgb['sec'], 0.24)),
        'INPUT_BG': t['input_bg'],
        'RAIL_BG': _hex_alpha(rgb['surf2'], 0.88),
        'HUD_BG': _hex_alpha(rgb['surf2'], 0.78 if light else 0.68),
        'OVERLAY_BG': _hex_alpha(rgb['bg'], 0.92 if light else 0.88),
        'LOG_ROW': _hex_alpha(rgb['card'], 0.88),
        'SCRIM_1': _hex_alpha(rgb['scrim'], 0.12 if light else 0.08),
        'SCRIM_2': _hex_alpha(rgb['scrim'], 0.28 if light else 0.22),
        'SCRIM_3': _hex_alpha(rgb['scrim'], 0.46 if light else 0.38),
        'SCRIM_4': _hex_alpha(rgb['scrim'], 0.64 if light else 0.54),
        'SCRIM_5': _hex_alpha(rgb['scrim'], 0.76 if light else 0.68),
        'SCRIM_6': _hex_alpha(rgb['scrim'], 0.84 if light else 0.78),
        'OUTLINE': '#ffffff99' if light else '#000000b0',
        'LINE': _hex_alpha(rgb['ink'], 0.14 if light else 0.12),
        'WARN': t['warn'],
    }
