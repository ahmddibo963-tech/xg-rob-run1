# -*- coding: utf-8 -*-
"""XG ROB RUN — Welcome Image Renderer (محرك صور الترحيب بنمط ProBot).

يبني صورة ترحيب 1000×400 حقيقية:
- خلفية مرفوعة من الإدارة أو قالب متدرج جاهز (aurora / sunset / emerald / midnight).
- صورة العضو داخل دائرة بحلقة بيضاء + نص الترحيب + اسم العضو + ترتيب العضو.
- النص إنجليزي مثل ProBot لضمان عرض صحيح (رسالة الترحيب العربية تُرسل في نفس الرسالة).
- الخطوط مرفقة مع المشروع (DejaVu — رخصة تسمح بإعادة التوزيع) مع بدائل ويندوز.
"""
import io
import os

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    PIL_OK = True
except Exception:  # Pillow غير مثبت — يعمل البوت كاملاً عدا صور الترحيب
    PIL_OK = False

ROOT = os.path.dirname(os.path.abspath(__file__))
W, H = 1000, 400

FONT_BOLD_CANDIDATES = [
    os.path.join(ROOT, "static", "fonts", "DejaVuSans-Bold.ttf"),
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
FONT_REG_CANDIDATES = [
    os.path.join(ROOT, "static", "fonts", "DejaVuSans.ttf"),
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

# القوالب الجاهزة: تدرج ثلاثي + لون مميز للنص الثانوي
TEMPLATES = {
    "aurora": {"stops": ((24, 22, 56), (88, 60, 160), (58, 101, 215)), "accent": (196, 181, 253)},
    "sunset": {"stops": ((74, 20, 63), (214, 69, 91), (255, 160, 80)), "accent": (254, 215, 170)},
    "emerald": {"stops": ((6, 44, 38), (16, 130, 98), (66, 189, 140)), "accent": (167, 243, 208)},
    "midnight": {"stops": ((9, 12, 26), (22, 30, 60), (44, 62, 110)), "accent": (150, 165, 255)},
}

TEMPLATE_NAMES = {"aurora": "Aurora", "sunset": "Sunset", "emerald": "Emerald", "midnight": "Midnight"}


def welcome_templates():
    """قائمة القوالب الجاهزة للعرض في الداشبورد: (المفتاح، الاسم، لون معاينة)."""
    preview = {"aurora": "#58351c", "sunset": "#d6455b", "emerald": "#108262", "midnight": "#2c3e6e"}
    preview = {"aurora": "#7C3AED", "sunset": "#F97316", "emerald": "#34D399", "midnight": "#5865F2"}
    return [(key, TEMPLATE_NAMES[key], preview[key]) for key in ("aurora", "sunset", "emerald", "midnight")]


def _font(size, bold=True):
    candidates = FONT_BOLD_CANDIDATES if bold else FONT_REG_CANDIDATES
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except (OSError, ValueError):
                continue
    return ImageFont.load_default()


def _gradient(stops, width, height):
    """تدرج رأسي ناعم عبر ثلاث نقاط لونية."""
    base = Image.new("RGB", (1, height))
    px = base.load()
    top, mid, bottom = stops
    for y in range(height):
        t = y / max(1, height - 1)
        if t <= 0.5:
            k = t / 0.5
            c = tuple(int(top[i] + (mid[i] - top[i]) * k) for i in range(3))
        else:
            k = (t - 0.5) / 0.5
            c = tuple(int(mid[i] + (bottom[i] - mid[i]) * k) for i in range(3))
        px[0, y] = c
    return base.resize((width, height))


def _decorative(img, accent):
    """دوائر شفافة ناعمة مثل خلفيات ProBot."""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    w, h = img.size
    d.ellipse((-160, -180, 320, 300), fill=accent + (52,))
    d.ellipse((w - 300, h - 240, w + 180, h + 240), fill=accent + (44,))
    d.ellipse((w - 420, -220, w - 40, 160), fill=(255, 255, 255, 26))
    overlay = overlay.filter(ImageFilter.GaussianBlur(38))
    img.alpha_composite(overlay)
    return img


def _cover_fit(background, width, height):
    """قص/تكيف الخلفية المرفوعة لتغطية كامل اللوحة."""
    bw, bh = background.size
    scale = max(width / bw, height / bh)
    new_size = (max(1, int(bw * scale)), max(1, int(bh * scale)))
    background = background.convert("RGB").resize(new_size)
    left = (new_size[0] - width) // 2
    top = (new_size[1] - height) // 2
    return background.crop((left, top, left + width, top + height)).convert("RGBA")


def _fit_text(draw, text, max_width, start_size, bold=True):
    """يصغّر الخط تدريجياً حتى يتسع النص داخل العرض المطلوب."""
    size = start_size
    while size > 14:
        font = _font(size, bold=bold)
        if draw.textlength(text, font=font) <= max_width:
            return font
        size -= 2
    return _font(14, bold=bold)


def _draw_avatar(img, avatar_bytes, cx, cy, radius):
    """صورة العضو داخل دائرة بحلقة بيضاء (أو دائرة بحرف اسم عند غياب الصورة)."""
    d = ImageDraw.Draw(img)
    d.ellipse((cx - radius - 6, cy - radius - 6, cx + radius + 6, cy + radius + 6),
              fill=(255, 255, 255, 235))
    mask = Image.new("L", (radius * 2, radius * 2), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, radius * 2, radius * 2), fill=255)
    piece = Image.new("RGBA", (radius * 2, radius * 2), (88, 101, 242, 255))
    if avatar_bytes:
        try:
            source = Image.open(io.BytesIO(avatar_bytes)).convert("RGBA")
            sw, sh = source.size
            scale = max(radius * 2 / sw, radius * 2 / sh)
            source = source.resize((max(1, int(sw * scale)), max(1, int(sh * scale))))
            left = (source.size[0] - radius * 2) // 2
            top = (source.size[1] - radius * 2) // 2
            piece = source.crop((left, top, left + radius * 2, top + radius * 2))
        except Exception:
            pass
    else:
        letter = Image.new("RGBA", (radius * 2, radius * 2), (0, 0, 0, 0))
        ld = ImageDraw.Draw(letter)
        font = _font(int(radius * 1.1), bold=True)
        ld.text((radius, radius), "?", font=font, fill=(255, 255, 255, 255), anchor="mm")
        piece = letter
    img.paste(piece, (cx - radius, cy - radius), mask)
    return img


def render_welcome_image(bg_path=None, template="aurora", avatar_bytes=None, username="",
                         server_name="", member_count=0, text="Welcome to {server}",
                         show_avatar=True, show_count=True):
    """يبني صورة الترحيب ويعيد بيانات PNG، أو None عند الفشل (أو بدون Pillow)."""
    if not PIL_OK:
        return None
    try:
        background = None
        if bg_path and os.path.isfile(bg_path):
            try:
                background = Image.open(bg_path)
            except Exception:
                background = None
        if background is not None:
            canvas = _cover_fit(background, W, H)
        else:
            tpl = TEMPLATES.get(template, TEMPLATES["aurora"])
            canvas = _gradient(tpl["stops"], W, H).convert("RGBA")
            canvas = _decorative(canvas, tpl["accent"])
            # شريط سفلي شفاف يحسّن قراءة النص
            strip = Image.new("RGBA", (W, 190), (0, 0, 0, 70))
            canvas.alpha_composite(strip, (0, H - 190))
        d = ImageDraw.Draw(canvas)

        y = 96
        if show_avatar:
            _draw_avatar(canvas, avatar_bytes, W // 2, 120, 62)
            y = 208

        text = (text or "Welcome").strip() or "Welcome"
        font_big = _fit_text(d, text, 880, 44, bold=True)
        d.text((W // 2, y), text, font=font_big, fill=(255, 255, 255, 255), anchor="mm")
        y += 46

        username = (username or "").strip()
        if username:
            uname = f"@{username}" if not username.startswith("@") and len(username) <= 24 else username[:40]
            font_mid = _fit_text(d, uname, 860, 30, bold=False)
            d.text((W // 2, y), uname, font=font_mid, fill=(236, 238, 245, 235), anchor="mm")
            y += 34

        if show_count and member_count and member_count > 0:
            small = _font(20, bold=False)
            d.text((W // 2, min(y + 6, H - 26)), f"You are member #{member_count}",
                   font=small, fill=(214, 218, 228, 220), anchor="mm")

        out = io.BytesIO()
        canvas.convert("RGB").save(out, format="PNG", optimize=True)
        return out.getvalue()
    except Exception:
        return None
