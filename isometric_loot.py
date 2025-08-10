# isometric_loot_dynamic_fov_fast.py — Dynamic FOV + perf + overlay controls + side-panel tabs + gear slots
# - Cached tile surfaces (fast)
# - DOUBLEBUF + vsync (if available)
# - Busy-loop tick for smooth pacing
# - Adaptive horizontal FOV (no cropping)
# - ARPG click/hold movement
# - Controls text now drawn OVER the map (never hidden)
# - Side panel tabs (Inventory default) with Diablo/PoE-style gear slots

import math, random, sys, json, os
import pygame

# ---------- DPI awareness (Windows) ----------
if sys.platform.startswith("win"):
    import ctypes
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

APP_TITLE = "Isometric ARPG — Dynamic FOV (Fast + Gear Panel)"
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "settings.json")

# UI & timing
UI_W = 360
FPS = 60

# Iso tiles
TILE_W, TILE_H = 64, 32
MAP_W, MAP_H = 120, 120

# Movement
PLAYER_SPEED_TPS = 8.0
PLAYER_RADIUS = 0.33
CLICK_HOLD_RETARGET = True

# Colors
BG_COLOR       = (22, 26, 32)
TEXT_COLOR     = (220, 230, 240)
MUTED_TEXT     = (160, 168, 180)
BTN_BG         = (34, 38, 44)
BTN_BG_HOVER   = (48, 54, 62)
BTN_ACTIVE     = (70, 90, 120)
PANEL_BG       = (18, 20, 24)
PLAY_BORDER    = (28, 32, 38)
FLOOR_COLOR    = (58, 72, 86)
FLOOR_HILITE   = (74, 88, 102)
WALL_COLOR     = (36, 44, 54)
WALL_EDGE      = (22, 28, 35)
PLAYER_COLOR   = (235, 240, 120)
LOOT_COLOR     = (120, 235, 180)
HL             = (120, 170, 255)
OVERLAY_BG     = (0, 0, 0, 140)

# ---------- Config ----------
DEFAULT_CONFIG = {
    "display_mode": "windowed",   # windowed | fullscreen | borderless
    "resolution": [1600, 900],
}

def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            data = json.load(open(CONFIG_PATH, "r"))
            cfg = DEFAULT_CONFIG.copy()
            cfg.update({k: data[k] for k in data if k in cfg})
            return cfg
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()

def save_config(cfg):
    try:
        json.dump(cfg, open(CONFIG_PATH, "w"), indent=2)
    except Exception:
        pass

def get_desktop_size():
    info = pygame.display.Info()
    return info.current_w, info.current_h

def apply_display(cfg):
    flags = pygame.RESIZABLE | pygame.DOUBLEBUF
    size = tuple(cfg["resolution"])
    if cfg["display_mode"] == "fullscreen":
        flags = pygame.FULLSCREEN | pygame.DOUBLEBUF
    elif cfg["display_mode"] == "borderless":
        size = get_desktop_size()
        flags = pygame.NOFRAME | pygame.RESIZABLE | pygame.DOUBLEBUF

    try:
        screen = pygame.display.set_mode(size, flags, vsync=1)
    except TypeError:
        screen = pygame.display.set_mode(size, flags)

    pygame.display.set_caption(f"{APP_TITLE} — {cfg['display_mode'].title()} {size[0]}x{size[1]}")
    return screen

# ---------- Init ----------
pygame.init()
cfg = load_config()
screen = apply_display(cfg)
clock = pygame.time.Clock()
font  = pygame.font.SysFont(None, 28)
big   = pygame.font.SysFont(None, 40)
small = pygame.font.SysFont(None, 22)

# ---------- Iso helpers ----------
def to_iso(tx, ty):
    return (tx - ty) * (TILE_W / 2.0), (tx + ty) * (TILE_H / 2.0)

def from_iso(ix, iy):
    fx = ix / (TILE_W / 2.0)
    fy = iy / (TILE_H / 2.0)
    return (fy + fx) / 2.0, (fy - fx) / 2.0

# ---------- Tile Surfaces (cached) ----------
def make_diamond_surface(fill, outline=None, top_highlight=False):
    surf = pygame.Surface((TILE_W, TILE_H), pygame.SRCALPHA)
    hw, hh = TILE_W // 2, TILE_H // 2
    pts = [(hw, 0), (TILE_W-0, hh), (hw, TILE_H-0), (0, hh)]
    pygame.draw.polygon(surf, fill, pts)
    if outline:
        pygame.draw.polygon(surf, outline, pts, 1)
    if top_highlight:
        pygame.draw.line(surf, FLOOR_HILITE, (hw, 0), (TILE_W-1, hh), 1)
    return surf

FLOOR_SURF = make_diamond_surface(FLOOR_COLOR, None, top_highlight=True)
WALL_SURF  = make_diamond_surface(WALL_COLOR, WALL_EDGE, top_highlight=False)

# ---------- World ----------
class Map:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.grid = [[1 for _ in range(h)] for _ in range(w)]  # 1=floor, 0=wall
        self.loot = set()
        self._generate()

    def _generate(self):
        random.seed()
        blob_count = 320
        for _ in range(blob_count):
            x = random.randrange(self.w); y = random.randrange(self.h)
            for _ in range(random.randint(12, 32)):
                self.grid[x][y] = 0
                x = max(1, min(self.w-2, x + random.choice([-1,0,1])))
                y = max(1, min(self.h-2, y + random.choice([-1,0,1])))
        cx, cy = self.w//2, self.h//2
        for x in range(cx-6, cx+7):
            for y in range(cy-6, cy+7):
                if 0 <= x < self.w and 0 <= y < self.h:
                    self.grid[x][y] = 1
        self.loot.clear()
        target = 200
        tries = 0
        while len(self.loot) < target and tries < 50000:
            tries += 1
            lx, ly = random.randrange(self.w), random.randrange(self.h)
            if self.grid[lx][ly] == 1:
                self.loot.add((lx, ly))

    def passable(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h and self.grid[x][y] == 1

game_map = Map(MAP_W, MAP_H)

# ---------- Camera ----------
def camera_origin_for_player(px, py, play_w, height):
    cx = play_w / 2.0
    cy = height * 0.55
    ipx, ipy = to_iso(px, py)
    return cx - ipx, cy - ipy

# ---------- Input mapping ----------
def logical_to_grid_point(mx, my, origin, play_w):
    if mx >= play_w:  # UI panel
        return None
    ox, oy = origin
    ix, iy = mx - ox, my - oy
    tx, ty = from_iso(ix, iy)
    tx = max(0.5, min(game_map.w - 1.5, tx))
    ty = max(0.5, min(game_map.h - 1.5, ty))
    return tx, ty

# ---------- Collision ----------
def rect_closest_point(rx0, ry0, rx1, ry1, px, py):
    cx = min(max(px, rx0), rx1)
    cy = min(max(py, ry0), ry1)
    return cx, cy

def resolve_collision(px, py):
    cx0, cy0 = int(math.floor(px)), int(math.floor(py))
    r = PLAYER_RADIUS
    for gy in range(cy0-2, cy0+3):
        for gx in range(cx0-2, cx0+3):
            if 0 <= gx < game_map.w and 0 <= gy < game_map.h and game_map.grid[gx][gy] == 0:
                rx0, ry0 = gx - 0.5, gy - 0.5
                rx1, ry1 = gx + 0.5, gy + 0.5
                cx, cy = rect_closest_point(rx0, ry0, rx1, ry1, px, py)
                dx, dy = px - cx, py - cy
                dist2 = dx*dx + dy*dy
                if dist2 < r*r:
                    dist = math.sqrt(dist2) if dist2 > 0 else 0.00001
                    push = (r - dist)
                    px += (dx / dist) * push
                    py += (dy / dist) * push
    return px, py

def move_toward(px, py, tx, ty, dt, speed_tps):
    dx, dy = tx - px, ty - py
    dist = math.hypot(dx, dy)
    if dist < 1e-4:
        return px, py, True
    step = speed_tps * dt
    if dist <= step:
        nx, ny = tx, ty
    else:
        nx, ny = px + (dx/dist)*step, py + (dy/dist)*step
    nx, _ = resolve_collision(nx, py)
    _, ny = resolve_collision(px, ny)
    nx, ny = resolve_collision(nx, ny)
    reached = (math.hypot(tx - nx, ty - ny) < 0.02)
    return nx, ny, reached

# ---------- Simple buttons ----------
class Button:
    def __init__(self, rect, text):
        self.rect = pygame.Rect(rect); self.text = text
    def draw(self, surf, hover, font_ref, active=False):
        base = BTN_ACTIVE if active else (BTN_BG_HOVER if hover else BTN_BG)
        pygame.draw.rect(surf, base, self.rect, border_radius=6)
        label = font_ref.render(self.text, True, TEXT_COLOR)
        surf.blit(label, (self.rect.x + (self.rect.w - label.get_width())//2,
                          self.rect.y + (self.rect.h - label.get_height())//2))
    def is_hover(self, mx, my): return self.rect.collidepoint(mx, my)

# ---------- States ----------
STATE_MENU, STATE_GAME, STATE_PAUSE, STATE_SETTINGS = "menu","game","pause","settings"
state = STATE_MENU

# Player state
player_x = game_map.w / 2.0
player_y = game_map.h / 2.0
target_x = player_x
target_y = player_y
move_active = False
mouse_down = False

# Menus
menu_buttons, pause_buttons, settings_widgets = [], [], {}

def list_resolutions():
    common = [
        (1280,720), (1366,768), (1600,900), (1920,1080),
        (2560,1440), (2560,1080), (3440,1440), (3840,2160)
    ]
    detected = pygame.display.list_modes() or []
    allm = set(common) | set(detected)
    return sorted([(w,h) for (w,h) in allm if w>=800 and h>=600], key=lambda x:(x[1],x[0]))

def build_main_menu(w,h):
    global menu_buttons
    menu_buttons = [
        Button((w//2-180, h//2-60, 360, 56), "Play"),
        Button((w//2-180, h//2+10, 360, 56), "Settings"),
        Button((w//2-180, h//2+80, 360, 56), "Quit"),
    ]
def build_pause_menu(w,h):
    global pause_buttons
    pause_buttons = [
        Button((w//2-180, h//2-60, 360, 56), "Resume"),
        Button((w//2-180, h//2+10, 360, 56), "Settings"),
        Button((w//2-180, h//2+80, 360, 56), "Main Menu"),
    ]
def build_settings_menu():
    global settings_widgets
    res_list = list_resolutions()
    try: idx = res_list.index(tuple(cfg["resolution"]))
    except ValueError: idx = 0
    settings_widgets = {
        "res_list": res_list, "res_index": idx,
        "display_mode": cfg["display_mode"], "dirty": False
    }

win_w, win_h = screen.get_size()
build_main_menu(win_w, win_h); build_pause_menu(win_w, win_h); build_settings_menu()

# ---------- Side Panel Tabs ----------
TABS = ["Inventory", "Stats", "Skills", "Map"]
active_tab = "Inventory"
tab_buttons = []  # rebuilt each frame (panel width/height can change)

# Simple inventory list (placeholder)
inventory_items = []

# Equipment slots layout (names + relative positions in panel)
EQUIP_SLOTS = [
    ("Helmet",   (0.50, 0.16)),
    ("Amulet",   (0.20, 0.22)),
    ("Ring 1",   (0.80, 0.22)),
    ("Chest",    (0.50, 0.30)),
    ("Weapon 1", (0.20, 0.38)),
    ("Offhand",  (0.80, 0.38)),
    ("Belt",     (0.50, 0.46)),
    ("Boots",    (0.50, 0.56)),
    ("Ring 2",   (0.20, 0.62)),
]
# slot rectangles will be computed from these anchors

def draw_slot(surf, x, y, w, h, title):
    rect = pygame.Rect(int(x - w//2), int(y - h//2), int(w), int(h))
    pygame.draw.rect(surf, (40, 46, 54), rect, border_radius=6)
    pygame.draw.rect(surf, (90, 100, 115), rect, 2, border_radius=6)
    cap = small.render(title, True, MUTED_TEXT)
    surf.blit(cap, (rect.centerx - cap.get_width()//2, rect.y - cap.get_height() - 2))
    return rect

def draw_side_panel(surface, play_w, height):
    """Draws the right-side panel + tab grid at the bottom, and returns a list of tab Button objects."""
    # Panel
    panel = pygame.Rect(play_w, 0, UI_W, height)
    pygame.draw.rect(surface, PANEL_BG, panel)

    # Title
    title = font.render(active_tab, True, TEXT_COLOR)
    surface.blit(title, (play_w + 16, 16))

    # --- Active view content ---
    inner_x = play_w + 16
    inner_w = UI_W - 32
    y = 56

    if active_tab == "Inventory":
        # Equipment slots grid (top area)
        slot_w, slot_h = 92, 60
        # Arrange relative positions inside a top box area (from y to y+~300)
        box_h = int(height * 0.46)
        top_area = pygame.Rect(inner_x, y, inner_w, box_h)
        pygame.draw.rect(surface, (24, 26, 30), top_area, border_radius=8)
        pygame.draw.rect(surface, (48, 54, 62), top_area, 1, border_radius=8)

        for name, (ax, ay) in EQUIP_SLOTS:
            sx = top_area.x + int(ax * top_area.w)
            sy = top_area.y + int(ay * top_area.h)
            draw_slot(surface, sx, sy, slot_w, slot_h, name)

        # Inventory list (bottom of panel)
        y_list = top_area.bottom + 12
        surface.blit(font.render("Backpack", True, TEXT_COLOR), (inner_x, y_list))
        y_list += 8
        list_area = pygame.Rect(inner_x, y_list + 20, inner_w, height - (y_list + 20) - 90)
        pygame.draw.rect(surface, (24, 26, 30), list_area, border_radius=8)
        pygame.draw.rect(surface, (48, 54, 62), list_area, 1, border_radius=8)

        # Render placeholder inventory items (newest first, capped)
        y_scroll = list_area.y + 8
        if not inventory_items:
            surface.blit(small.render("(empty)", True, MUTED_TEXT), (list_area.x + 10, y_scroll))
        else:
            for it in inventory_items[-24:][::-1]:
                surface.blit(small.render(f"• {it}", True, TEXT_COLOR), (list_area.x + 10, y_scroll))
                y_scroll += 20

    else:
        # Stubs for other tabs — keeps UI stable
        stub = small.render(f"{active_tab} view coming soon…", True, MUTED_TEXT)
        surface.blit(stub, (inner_x, y))

    # --- Tab grid at bottom ---
    tabs_h = 64
    tabs_rect = pygame.Rect(play_w, height - tabs_h, UI_W, tabs_h)
    pygame.draw.rect(surface, (14, 16, 18), tabs_rect)
    # 4 tabs, evenly spaced
    btn_w = (UI_W - 5*10) // 4  # 10px paddings
    btn_h = 40
    btns = []
    for i, label in enumerate(TABS):
        bx = play_w + 10 + i*(btn_w + 10)
        by = height - tabs_h + (tabs_h - btn_h)//2
        btns.append(Button((bx, by, btn_w, btn_h), label))

    mx, my = pygame.mouse.get_pos()
    for b in btns:
        b.draw(surface, b.is_hover(mx, my), small, active=(b.text == active_tab))

    return btns

# ---------- Top-left controls overlay (drawn AFTER the map) ----------
def draw_controls_overlay(surface, play_w):
    # semi-transparent backdrop
    pad = 6
    text = "Click/hold to move • Esc: Pause • R: New map"
    tip = small.render(text, True, TEXT_COLOR)
    bg = pygame.Surface((tip.get_width() + pad*2, tip.get_height() + pad*2), pygame.SRCALPHA)
    bg.fill(OVERLAY_BG)
    # place at top-left *inside* the play area, but over the map
    surface.blit(bg, (8, 8))
    surface.blit(tip, (8 + pad, 8 + pad))

# ---------- Menus ----------
def draw_menu(surf, w,h):
    title = big.render("Main Menu", True, TEXT_COLOR)
    surf.blit(title, (w//2 - title.get_width()//2, h//2 - 140))
    mx, my = pygame.mouse.get_pos()
    for b in menu_buttons: b.draw(surf, b.is_hover(mx,my), big)
def handle_menu_click(mx,my):
    for b in menu_buttons:
        if b.is_hover(mx,my):
            if b.text=="Play": return "play"
            if b.text=="Settings": return "settings"
            if b.text=="Quit": pygame.quit(); sys.exit()
    return None

def draw_pause(surf, w,h):
    title = big.render("Paused", True, TEXT_COLOR)
    surf.blit(title, (w//2 - title.get_width()//2, h//2 - 140))
    mx, my = pygame.mouse.get_pos()
    for b in pause_buttons: b.draw(surf, b.is_hover(mx,my), big)
def handle_pause_click(mx,my):
    for b in pause_buttons:
        if b.is_hover(mx,my):
            if b.text=="Resume": return "resume"
            if b.text=="Settings": return "settings"
            if b.text=="Main Menu": return "menu"
    return None

def list_resolutions():
    common = [
        (1280,720), (1366,768), (1600,900), (1920,1080),
        (2560,1440), (2560,1080), (3440,1440), (3840,2160)
    ]
    detected = pygame.display.list_modes() or []
    allm = set(common) | set(detected)
    return sorted([(w,h) for (w,h) in allm if w>=800 and h>=600], key=lambda x:(x[1],x[0]))

def draw_settings(surf, w,h):
    title = big.render("Settings", True, TEXT_COLOR); surf.blit(title, (60, 40))
    y = 120
    # Resolution
    surf.blit(font.render("Resolution", True, TEXT_COLOR), (60, y))
    res = settings_widgets["res_list"][settings_widgets["res_index"]] if settings_widgets["res_list"] else tuple(cfg["resolution"])
    surf.blit(font.render(f"{res[0]} x {res[1]}", True, MUTED_TEXT), (260, y))
    dec = Button((520, y-8, 40, 34), "<"); inc = Button((568, y-8, 40, 34), ">")
    # Display mode
    y += 50
    surf.blit(font.render("Display Mode", True, TEXT_COLOR), (60, y))
    surf.blit(font.render(settings_widgets["display_mode"].title(), True, MUTED_TEXT), (260, y))
    dm_left  = Button((520, y-8, 40, 34), "<"); dm_right = Button((568, y-8, 40, 34), ">")
    # Apply / Back
    y += 80
    apply_btn = Button((60, y, 160, 48), "Apply")
    back_btn  = Button((240, y, 160, 48), "Back")
    mx, my = pygame.mouse.get_pos()
    for b in (dec,inc,dm_left,dm_right,apply_btn,back_btn): b.draw(surf, b.is_hover(mx,my), font)
    return {"res_dec":dec,"res_inc":inc,"dm_left":dm_left,"dm_right":dm_right,"apply":apply_btn,"back":back_btn}

def handle_settings_click(mx,my,buttons):
    sw = settings_widgets
    def cycle(lst, idx, step): return (idx+step)%len(lst) if lst else 0
    for name, btn in buttons.items():
        if btn.is_hover(mx,my):
            if name=="res_dec":
                sw["res_index"]=cycle(sw["res_list"],sw["res_index"],-1); sw["dirty"]=True
            elif name=="res_inc":
                sw["res_index"]=cycle(sw["res_list"],sw["res_index"],+1); sw["dirty"]=True
            elif name in ("dm_left","dm_right"):
                modes=["windowed","fullscreen","borderless"]
                i=modes.index(sw["display_mode"]); i=(i+(-1 if name=="dm_left" else 1))%len(modes)
                sw["display_mode"]=modes[i]; sw["dirty"]=True
            elif name=="apply":
                if sw["res_list"]:
                    r = sw["res_list"][sw["res_index"]]
                    cfg["resolution"]=[int(r[0]),int(r[1])]
                cfg["display_mode"]=sw["display_mode"]
                save_config(cfg)
                global screen
                screen = apply_display(cfg)
                w,h = screen.get_size()
                build_main_menu(w,h); build_pause_menu(w,h)
                sw["dirty"]=False
            elif name=="back":
                return "back"
    return None

# ---------- Build menus ----------
win_w, win_h = screen.get_size()
menu_buttons = [
    Button((win_w//2-180, win_h//2-60, 360, 56), "Play"),
    Button((win_w//2-180, win_h//2+10, 360, 56), "Settings"),
    Button((win_w//2-180, win_h//2+80, 360, 56), "Quit"),
]
pause_buttons = [
    Button((win_w//2-180, win_h//2-60, 360, 56), "Resume"),
    Button((win_w//2-180, win_h//2+10, 360, 56), "Settings"),
    Button((win_w//2-180, win_h//2+80, 360, 56), "Main Menu"),
]
res_list = list_resolutions()
try: res_idx = res_list.index(tuple(cfg["resolution"]))
except ValueError: res_idx = 0
settings_widgets = {"res_list":res_list,"res_index":res_idx,"display_mode":cfg["display_mode"],"dirty":False}

# ---------- Game draw ----------
def draw_world(surf, width, height):
    play_w = max(200, width - UI_W)

    # Play border
    pygame.draw.rect(surf, PLAY_BORDER, pygame.Rect(0, 0, play_w, height), 2)

    ox, oy = camera_origin_for_player(player_x, player_y, play_w, height)

    # Visible tile range — tightened padding for perf
    tiles_pad = 4
    tiles_w = int((play_w / (TILE_W/2)) + (height / (TILE_W/2))) // 2 + tiles_pad
    tiles_h = tiles_w
    cx, cy = int(player_x), int(player_y)
    gx0, gx1 = max(0, cx - tiles_w), min(game_map.w-1, cx + tiles_w)
    gy0, gy1 = max(0, cy - tiles_h), min(game_map.h-1, cy + tiles_h)

    # Floors (blit cached)
    for s in range(gx0+gy0, gx1+gy1+1):
        for gx in range(gx0, gx1+1):
            gy = s - gx
            if gy0 <= gy <= gy1:
                ix, iy = to_iso(gx, gy)
                cxp, cyp = ox + ix - TILE_W/2, oy + iy - TILE_H/2
                surf.blit(FLOOR_SURF, (int(cxp), int(cyp)))

    # Walls (blit cached)
    for s in range(gx0+gy0, gx1+gy1+1):
        for gx in range(gx0, gx1+1):
            gy = s - gx
            if gy0 <= gy <= gy1 and game_map.grid[gx][gy] == 0:
                ix, iy = to_iso(gx, gy)
                cxp, cyp = ox + ix - TILE_W/2, oy + iy - TILE_H/2
                surf.blit(WALL_SURF, (int(cxp), int(cyp)))

    # Loot markers
    for (lx, ly) in list(game_map.loot):
        if gx0 <= lx <= gx1 and gy0 <= ly <= gy1:
            ix, iy = to_iso(lx, ly)
            cxp, cyp = int(ox + ix), int(oy + iy)
            pygame.draw.circle(surf, LOOT_COLOR, (cxp, cyp - TILE_H//4), 5)

    # Player
    p_ix, p_iy = to_iso(player_x, player_y)
    pcx, pcy = int(ox + p_ix), int(oy + p_iy)
    pygame.draw.circle(surf, PLAYER_COLOR, (pcx, pcy - TILE_H//3), 10)

    # Side panel (tabs and content)
    # Draw AFTER the map so it’s always on top
    global tab_buttons
    tab_buttons = draw_side_panel(surf, play_w, height)

    # Draw controls overlay LAST so it can’t be covered
    draw_controls_overlay(surf, play_w)

# ---------- Main loop ----------
STATE_MENU, STATE_GAME, STATE_PAUSE, STATE_SETTINGS
state = STATE_MENU

running = True
while running:
    dt = clock.tick_busy_loop(FPS) / 1000.0
    width, height = screen.get_size()
    play_w = max(200, width - UI_W)

    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            running = False

        elif event.type == pygame.VIDEORESIZE:
            # menus auto layout by reading current size each draw; no rebuild needed here
            pass

        elif event.type == pygame.KEYDOWN:
            if state == STATE_GAME:
                if event.key == pygame.K_ESCAPE: state = STATE_PAUSE
                elif event.key == pygame.K_r:
                    game_map = Map(MAP_W, MAP_H)
                    player_x, player_y = game_map.w/2.0, game_map.h/2.0
                    target_x, target_y = player_x, player_y
                    move_active = False
            else:
                if event.key == pygame.K_ESCAPE:
                    if state == STATE_SETTINGS: state = STATE_PAUSE
                    elif state == STATE_PAUSE: state = STATE_GAME
                    elif state == STATE_MENU:
                        pygame.quit(); sys.exit()

        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            mx, my = event.pos
            if state == STATE_GAME:
                # Check clicks on side-panel tabs first
                clicked_tab = False
                for b in tab_buttons:
                    if b.is_hover(mx, my):
                        active_tab = b.text
                        clicked_tab = True
                        break
                if clicked_tab:
                    continue

                mouse_down = True
                origin = camera_origin_for_player(player_x, player_y, play_w, height)
                gp = logical_to_grid_point(mx, my, origin, play_w)
                if gp: target_x, target_y = gp; move_active = True

            elif state == STATE_MENU:
                action = handle_menu_click(mx, my)
                if action == "play": state = STATE_GAME
                elif action == "settings": settings_widgets["dirty"]=False; state = STATE_SETTINGS

            elif state == STATE_PAUSE:
                action = handle_pause_click(mx, my)
                if action == "resume": state = STATE_GAME
                elif action == "settings": settings_widgets["dirty"]=False; state = STATE_SETTINGS
                elif action == "menu": state = STATE_MENU

            elif state == STATE_SETTINGS:
                buttons = draw_settings(screen, width, height)
                action = handle_settings_click(mx, my, buttons)
                if action == "back": state = STATE_PAUSE

        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            mouse_down = False
            if not CLICK_HOLD_RETARGET: move_active = False

    # Update
    if state == STATE_GAME:
        if CLICK_HOLD_RETARGET and mouse_down:
            mx, my = pygame.mouse.get_pos()
            origin = camera_origin_for_player(player_x, player_y, play_w, height)
            gp = logical_to_grid_point(mx, my, origin, play_w)
            if gp: target_x, target_y = gp; move_active = True

        if move_active:
            player_x, player_y, reached = move_toward(player_x, player_y, target_x, target_y, dt, PLAYER_SPEED_TPS)
            if reached: move_active = False
            cx, cy = int(round(player_x)), int(round(player_y))
            if (cx, cy) in game_map.loot and game_map.passable(cx, cy):
                game_map.loot.remove((cx, cy))
                # add a placeholder item to the list
                inventory_items.append("Dropped Shiny Thing")

    # Draw
    screen.fill(BG_COLOR)
    if state == STATE_MENU:
        draw_menu(screen, width, height)
    elif state == STATE_GAME:
        draw_world(screen, width, height)  # this now draws panel + overlay too
    elif state == STATE_PAUSE:
        draw_world(screen, width, height)
        overlay = pygame.Surface((width, height), pygame.SRCALPHA); overlay.fill((0,0,0,140))
        screen.blit(overlay, (0,0)); draw_pause(screen, width, height)
    elif state == STATE_SETTINGS:
        draw_settings(screen, width, height)

    pygame.display.flip()

pygame.quit()
sys.exit()
