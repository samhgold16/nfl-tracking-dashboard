# REFERENCE ONLY: throwaway mockup from an earlier project, kept because it draws a working
# field, players, LOS and line to gain. It expects fonts in fonts/ttf/ and writes to out/,
# so it does not run as-is from this folder. field_themes.png is its output.
import glob
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.patches import Rectangle, Circle
import matplotlib.patheffects as pe

for f in glob.glob("fonts/ttf/*.ttf"):
    fm.fontManager.addfont(f)

W, L = 160 / 3, 120.0
HASH = 70.75 / 3  # 70'9" from each sideline
NUM_Y = 12 + 1  # number center: bottom 12 yd in, 6 ft (2 yd) tall

THEMES = {
    "editorial": dict(bg="#f2f1ec", field="#e9e7df", ez="#dedbd1", line="#c3bfb3", major="#aeaa9d",
                      num="#b3ae9f", edge="#f2f1ec", ez_text="#c9c5b8"),
    "broadcast": dict(bg="#f2f1ec", field="#4f7d5a", ez="#436e4d", line="#e9efe9", major="#ffffff",
                      num="#e9efe9", edge="#ffffff", ez_text="#6f9a78"),
}
ROLE = {"off": "#2a5fa8", "def": "#c2410c"}
MUTED = {"off": "#a9bcd9", "def": "#e7b39b"}
BALL, INK, INK2, LTG = "#5b3a1e", "#1f1e1b", "#5f5c55", "#d9a400"


def draw_field(ax, th, detail="minimal", xlim=(0, 120), ylim=(0, W), numbers=True, font="DejaVu Sans"):
    t = THEMES[th]
    ax.set_facecolor(t["bg"])
    ax.add_patch(Rectangle((0, 0), L, W, fc=t["field"], ec="none", zorder=0))
    for x0 in (0, 110):
        ax.add_patch(Rectangle((x0, 0), 10, W, fc=t["ez"], ec="none", zorder=0))
    step = 5 if detail == "full" else 10
    for x in np.arange(10, 111, step):
        major = x in (10, 110) or x % 10 == 0
        ax.plot([x, x], [0, W], color=t["major"] if major else t["line"],
                lw=1.4 if x in (10, 110) else (0.9 if major else 0.6), zorder=1)
    if detail == "full":
        xs = [x for x in range(11, 110) if x % 5]
        for y0, y1 in [(0.2, 0.2 + 2 / 3), (W - 0.2 - 2 / 3, W - 0.2), (HASH - 2 / 3, HASH), (W - HASH, W - HASH + 2 / 3)]:
            ax.vlines(xs, y0, y1, color=t["line"], lw=0.6, zorder=1)
        for x in (12, 108):  # try line, 3 ft wide at center
            ax.plot([x, x], [W / 2 - 0.5, W / 2 + 0.5], color=t["line"], lw=0.8, zorder=1)
    else:  # minimal: hash marks only at 5-yd lines as small ticks
        for x in np.arange(15, 110, 5):
            for y in (HASH, W - HASH):
                ax.plot([x, x], [y - 0.33, y + 0.33], color=t["line"], lw=0.6, zorder=1)
    ax.add_patch(Rectangle((0, 0), L, W, fc="none", ec=t["major"], lw=1.4, zorder=2))
    if numbers:
        for x in range(20, 101, 10):
            n = x - 10 if x <= 60 else 110 - x
            lab = f"{n}"
            if xlim[0] - 2 <= x <= xlim[1] + 2:
                ax.text(x, NUM_Y, lab, ha="center", va="center", fontsize=13, color=t["num"],
                        family=font, weight="bold", zorder=1, clip_on=True)
                ax.text(x, W - NUM_Y, lab, ha="center", va="center", fontsize=13, color=t["num"],
                        family=font, weight="bold", rotation=180, zorder=1, clip_on=True)
    ax.set_xlim(*xlim); ax.set_ylim(*ylim); ax.set_aspect("equal"); ax.axis("off")


def synth_play(rng):
    los = 45.0
    off = [(los - 1, 26.67 + d) for d in (-2.4, -1.2, 0, 1.2, 2.4)]
    off += [(los - 5, 26.67), (los - 7, 28.5), (los - 1, 21.3), (los - 1, 8.0), (los - 1.5, 38.0), (los - 1, 47.5)]
    off_n = [72, 65, 60, 77, 70, 7, 22, 88, 11, 17, 13]
    de = [(los + 1.3, y) for y in (21.8, 25.6, 28.2, 31.6)]
    de += [(los + 5, y) for y in (20.0, 26.7, 33.5)] + [(los + 1.2, 8.0), (los + 6, 45.5), (los + 13, 19.0), (los + 12, 36.0)]
    de_n = [95, 97, 93, 91, 54, 52, 44, 21, 24, 32, 29]
    return los, np.array(off), off_n, np.array(de), de_n


def trail(start, n=12):
    t = np.linspace(0, 1, n)
    return np.c_[start[0] + 9 * t ** 1.3, start[1] + 1.8 * t ** 2]


def draw_players(ax, th, play, focal=(("off", 8), ("def", 7)), font_num="DejaVu Sans", r=0.95, fs=7.5):
    los, off, off_n, de, de_n = play
    t = THEMES[th]
    ax.plot([los, los], [0, W], color=INK, lw=1.2, zorder=3)
    ax.plot([los + 10, los + 10], [0, W], color=LTG, lw=1.6, zorder=3)
    for role, pts, nums in (("off", off, off_n), ("def", de, de_n)):
        for i, (p, n) in enumerate(zip(pts, nums)):
            is_focal = (role, i) in focal
            if is_focal:
                tr = trail(p) if role == "off" else trail(p) + np.array([0.6, 0.5])
                ax.plot(tr[:, 0], tr[:, 1], color=ROLE[role], lw=1.6, alpha=0.55, zorder=4, solid_capstyle="round")
                p = tr[-1]
            col = ROLE[role] if is_focal else MUTED[role]
            ax.add_patch(Circle(p, r, fc=col, ec=t["edge"], lw=0.8, zorder=5))
            if is_focal:
                ax.add_patch(Circle(p, r + 0.45, fc="none", ec=INK, lw=1.3, zorder=5))
            ax.text(p[0], p[1] - 0.03, str(n), ha="center", va="center", fontsize=fs, color="white",
                    family=font_num, weight="bold", zorder=6, clip_on=True)
    ax.add_patch(Circle((los - 0.1, 26.67), 0.35, fc=BALL, ec="white", lw=0.6, zorder=6))


def header(fig, fonts, title, sub, source="Data: synthetic play · Watched The Stats"):
    fig.text(0.03, 0.955, title, fontsize=15, weight="bold", family=fonts["head"], color=INK, va="top")
    fig.text(0.03, 0.885, sub, fontsize=10.5, family=fonts["body"], color=INK2, va="top")
    fig.text(0.03, 0.03, source, fontsize=8, family=fonts["mono"], color=INK2)


PAIRS = {
    "A · IBM Plex Sans / Plex Sans Condensed / Plex Mono": dict(head="IBM Plex Sans", body="IBM Plex Sans", num="IBM Plex Sans Condensed", mono="IBM Plex Mono"),
    "B · Source Serif 4 / Inter / JetBrains Mono": dict(head="Source Serif 4", body="Inter", num="Inter", mono="JetBrains Mono"),
    "C · Barlow / Barlow Condensed / DM Mono": dict(head="Barlow", body="Barlow", num="Barlow Condensed", mono="DM Mono"),
    "D · Libre Franklin / Atkinson Hyperlegible Mono": dict(head="Libre Franklin", body="Libre Franklin", num="Libre Franklin", mono="Atkinson Hyperlegible Mono"),
}

rng = np.random.default_rng(7)
play = synth_play(rng)

# 1) font specimens on the editorial field, zoomed to the LOS box
for k, (name, fnt) in enumerate(PAIRS.items()):
    fig = plt.figure(figsize=(8, 4.6), dpi=150, facecolor=THEMES["editorial"]["bg"])
    ax = fig.add_axes([0.02, 0.09, 0.96, 0.74])
    draw_field(ax, "editorial", xlim=(28, 72), ylim=(0, W), font=fnt["head"])
    draw_players(ax, "editorial", play, font_num=fnt["num"])
    header(fig, fnt, "No. 11 beat press coverage for 3.1 yds of separation",
           f"Frames 1–12 after the snap · 1st & 10 at own 35 · font pairing {name[0]}")
    fig.text(0.97, 0.03, name, fontsize=7.5, family=fnt["body"], color=INK2, ha="right")
    fig.savefig(f"out/font_{'ABCD'[k]}.png", facecolor=fig.get_facecolor())
    plt.close(fig)

# 2) field themes and detail levels, full field
fnt = PAIRS["A · IBM Plex Sans / Plex Sans Condensed / Plex Mono"]
fig, axes = plt.subplots(2, 2, figsize=(14, 7.2), dpi=130, facecolor=THEMES["editorial"]["bg"])
for ax, (th, det) in zip(axes.flat, [("editorial", "minimal"), ("editorial", "full"), ("broadcast", "minimal"), ("broadcast", "full")]):
    draw_field(ax, th, detail=det, font=fnt["head"])
    draw_players(ax, th, play, font_num=fnt["num"], r=0.85, fs=5)
    ax.set_title(f"theme='{th}', detail='{det}'", fontsize=11, family=fnt["mono"], color=INK2, loc="left")
fig.tight_layout()
fig.savefig("out/field_themes.png", facecolor=fig.get_facecolor())
plt.close(fig)

# 3) matchup zoom (press coverage) in full detail
fig = plt.figure(figsize=(6, 6), dpi=150, facecolor=THEMES["editorial"]["bg"])
ax = fig.add_axes([0.03, 0.1, 0.94, 0.72])
draw_field(ax, "editorial", detail="full", xlim=(41, 57), ylim=(2, 18), font=fnt["head"])
draw_players(ax, "editorial", play, font_num=fnt["num"], r=0.6, fs=9)
header(fig, fnt, "Press at the line: CB No. 21 vs WR No. 11", "view='matchup', pad=6 yds · detail='full'")
fig.savefig("out/matchup_zoom.png", facecolor=fig.get_facecolor())
plt.close(fig)
print("done")
