"""Generated locally for integration checks. No personal documents or network requests."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas


def samples():
    font = next((p for p in (Path("C:/Windows/Fonts/msyh.ttc"),
                              Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"))
                 if p.exists()), None)
    latin = ImageFont.truetype(str(font), 56) if font else ImageFont.load_default(size=56)
    image = Image.new("RGB", (1400, 440), "white")
    draw = ImageDraw.Draw(image)
    if font:
        draw.text((80, 65), "图书馆借阅指南", font=latin, fill="black")
        draw.text((80, 175), "借阅期限为 28 天。", font=latin, fill="black")
    draw.text((80, 285), "LIBRARY GUIDE 2026", font=latin, fill="black")
    result = {}
    for kind in ("png", "jpeg"):
        out = BytesIO()
        image.save(out, format=kind.upper(), quality=98)
        result[kind] = out.getvalue()
    for name in ("scan", "mixed"):
        out = BytesIO()
        pdf = Canvas(out, pagesize=(700, 430))
        if name == "mixed":
            pdf.drawString(40, 350, "Native text only")
            pdf.showPage()
            pdf.showPage()
        pdf.drawImage(ImageReader(image), 0, 110, width=700, height=220)
        pdf.showPage()
        pdf.save()
        result[name] = out.getvalue()
    for key, size in (("blank", (640, 320)), ("wide", (16001, 10))):
        out = BytesIO()
        Image.new("L", size, 255).save(out, format="PNG")
        result[key] = out.getvalue()
    return result, bool(font)
