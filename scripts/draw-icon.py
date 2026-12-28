"""Draw the extension's two images (.SmallImage.png, .LargeImage.png: the names Altium looks for). Needs Pillow."""
import os

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "extension", "AdomWorkspace", "AdomWorkspace", "Images")
S = 16                                          # drawn large, then scaled down for smooth edges
CARD, DECK, STEEL, STONE, SHADE, NODE = "#E4E2D8", "#123A63", "#1C6FA8", "#B9A27E", "#957F5E", "#E08A1E"


def draw(size, panels, thick):
    """A steel arch bridge after the Sydney Harbour Bridge: trussed arch, deck hung through it, stone pylons at both ends.
    The deck ends in the pads of a circuit track."""
    n = 200 * S
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    px = lambda *v: [round(x * S) for x in v]

    def line(a, b, w, c):
        d.line(px(*a, *b), fill=c, width=round(w * S))
        for p in (a, b):
            dot(*p, w / 2, c)
    dot = lambda x, y, r, c: d.ellipse(px(x - r, y - r, x + r, y + r), fill=c)
    d.rounded_rectangle(px(2, 2, 198, 198), radius=22 * S, fill=CARD)
    left, right, deck = 44, 156, 124
    curve = lambda x, crown, foot: crown + (foot - crown) * ((x - 100) / (100 - left)) ** 2
    lower, upper = (lambda x: curve(x, 80, 146)), (lambda x: curve(x, 60, 100))
    xs = [left + (right - left) * i / panels for i in range(panels + 1)]
    for x in xs[1:-1]:                          # hangers, from the arch down to the deck
        if lower(x) < deck:
            line((x, lower(x)), (x, deck), thick * 0.4, STEEL)
    for i, x in enumerate(xs):                  # the truss: posts, and diagonals that fall towards the middle
        line((x, upper(x)), (x, lower(x)), thick * 0.5, STEEL)
        if i < panels:
            a, b = (x, xs[i + 1]) if i < panels // 2 else (xs[i + 1], x)
            line((a, upper(a)), (b, lower(b)), thick * 0.5, STEEL)
    for chord in (upper, lower):
        pts = [(x / 2, chord(x / 2)) for x in range(left * 2, right * 2 + 1)]
        for a, b in zip(pts, pts[1:]):
            line(a, b, thick, STEEL)
    line((16, deck), (184, deck), thick * 1.4, DECK)
    for x in (34, 166):                         # pylons, a little narrower at the top, with a cap
        d.polygon(px(x - 9, 158, x - 7, 88, x + 7, 88, x + 9, 158), fill=STONE)
        d.polygon(px(x + 2, 158, x + 2, 88, x + 7, 88, x + 9, 158), fill=SHADE)
        d.rectangle(px(x - 9, 84, x + 9, 90), fill=SHADE)
    for x in (16, 184):
        dot(x, deck, thick * 1.5, NODE)
        dot(x, deck, thick * 0.6, CARD)
    return im.resize((size, size), Image.LANCZOS)


os.makedirs(OUT, exist_ok=True)
draw(198, 10, 5).save(os.path.join(OUT, ".LargeImage.png"), optimize=True)
draw(64, 6, 7).save(os.path.join(OUT, ".SmallImage.png"), optimize=True)
