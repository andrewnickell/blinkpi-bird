"""Read-only views of the existing archive. No additional inference."""
from collections import Counter
from datetime import datetime, timedelta
from io import BytesIO
import re

from fastapi import Query, Response

from .library import _bounds, _common, _name_key, _timestamp


def briefing(rows, now, since=None):
    cutoff = since if since and since <= now else now.replace(hour=0, minute=0, second=0, microsecond=0)
    recent, memories, seen = [], [], set()
    species, discoveries = Counter(), []
    for row in rows:
        if not row["timestamp"]:
            continue
        when = row["timestamp"].astimezone(now.tzinfo)
        if when.year < now.year and (when.month, when.day) == (now.month, now.day):
            memories.append(row)
        if when > now:
            continue
        fresh = when >= cutoff
        if fresh:
            recent.append(row)
        for name in dict.fromkeys(_common(o["name"]) for o in row["observations"]):
            key = _name_key(name)
            if fresh:
                species[name] += 1
                if key not in seen:
                    discoveries.append(name)
            seen.add(key)
    return {"count": len(recent), "species": len(species), "new": discoveries[:4],
            "leader": species.most_common(1)[0][0] if species else None,
            "latest": recent[-1]["id"] if recent else None,
            "memories": [{"id": r["id"], "name": _common(r["display_species"]),
                          "year": r["timestamp"].astimezone(now.tzinfo).year} for r in memories[-5:][::-1]]}


def annual(rows, year, zone, folder, title, camera):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor
    from reportlab.lib.utils import ImageReader
    from PIL import Image, ImageOps

    months, counts, first = Counter(), Counter(), {}
    photos = []
    for row in rows:
        if not row["timestamp"]:
            continue
        stamp = row["timestamp"].astimezone(zone)
        if stamp.year != year:
            continue
        months[stamp.month] += 1
        for name in dict.fromkeys(_common(o["name"]) for o in row["observations"]):
            counts[name] += 1
            first.setdefault(name, stamp.strftime("%b %d"))
        if row["thumb"] and re.fullmatch("[0-9a-f]{64}", row["id"]):
            photos.append(row)
    out = BytesIO()
    pdf = Canvas(out, pagesize=(612, 792))
    pdf.setTitle(f"blinkybird | {year} in the garden")

    def label(x, y, value, size=11, font="Helvetica", color="#244232", width=524):
        pdf.setFillColor(HexColor(color))
        pdf.setFont(font, size)
        value = str(value).replace("\n", " ")[:150]
        if pdf.stringWidth(value, font, size) > width:
            while value and pdf.stringWidth(value + "...", font, size) > width:
                value = value[:-1]
            value += "..."
        pdf.drawString(x, y, value)

    def page(heading):
        pdf.setFillColor(HexColor("#faf9f1"))
        pdf.rect(0, 0, 612, 792, fill=1, stroke=0)
        label(44, 744, f"blinkybird     /     {year}     /     {camera or 'All cameras'}", 12)
        label(44, 690, heading, 35, "Times-Bold")
        label(44, 32, title, 12, "Times-Italic", width=470)
        label(550, 32, pdf.getPageNumber())

    page("A year in the garden")
    label(44, 646, f"{sum(months.values()):,} recordings     /     {len(counts)} bird species     /     {sum(r['favorite'] for r in photos)} favorite photos", 15)
    label(44, 586, "Recordings by month", 21, "Times-Bold")
    for m in range(1, 13):
        x = 44 + (m-1)*44
        h = 112 * months[m] / max(months.values(), default=1)
        pdf.setFillColor(HexColor("#537355"))
        pdf.roundRect(x, 420, 29, max(2, h), 2, fill=1, stroke=0)
        label(x, 428+h, months[m], 9)
        label(x, 400, datetime(2000,m,1).strftime("%b"), 10)
    label(44, 348, "Moments to remember" if photos else "From the journal", 21, "Times-Bold")
    if not photos:
        label(44, 310, "No saved photographs for this year.")
    used = set()
    for row in sorted(photos, key=lambda r: (r["favorite"], r["score"]), reverse=True):
        name = _common(row["display_species"])
        if name in used:
            continue
        path = folder / "thumbs" / (row["id"] + ".jpg")
        if path.is_symlink():
            continue
        try:
            with Image.open(path) as source:
                image = ImageOps.fit(source.convert("RGB"), (720, 510))
                x = 44 + 268*len(used)
                pdf.drawImage(ImageReader(image), x, 140, 256, 181)
        except (OSError, ValueError):
            continue
        label(x, 112, name, 16, "Times-Bold", width=254)
        label(x, 92, row["timestamp"].astimezone(zone).strftime("%B %d"))
        used.add(name)
        if len(used) == 2:
            break
    for index, (name, total) in enumerate(counts.most_common()):
        pos = index % 22
        if not pos:
            pdf.showPage()
            page("Birds seen and heard")
            label(44, 654, "Species")
            label(382, 654, "First this year")
            label(505, 654, "Recordings")
        y = 622 - pos*26
        label(44, y, name, 14, "Times-Roman", width=325)
        label(382, y, first[name])
        label(505, y, total)
    pdf.save()
    return out.getvalue()


def install_journal(app, library, settings, demo):
    @app.get("/api/briefing")
    def brief(camera: str = "", since: str = "", zone_name: str = Query("", max_length=100),
              offset_minutes: int = Query(0, ge=-840, le=840)):
        zone = _bounds("", "", offset_minutes, zone_name)[2]
        return briefing(library()._camera_rows(camera), datetime.now(zone), _timestamp(since))

    @app.get("/api/frame-photos")
    def frames(camera: str = ""):
        rows = [r for r in reversed(library()._camera_rows(camera)) if r["thumb"]]
        favorites = [r for r in rows if r["favorite"]]
        return {"favorites": bool(favorites), "photos": [
            {k: r[k] for k in ("id", "seen_at", "camera", "display_species")} for r in (favorites or rows)[:300]]}

    @app.get("/api/annual.pdf")
    def report(year: int = Query(..., ge=1900, le=9999), camera: str = Query("", max_length=100),
               zone_name: str = Query("", max_length=100), offset_minutes: int = Query(0, ge=-840, le=840)):
        zone = _bounds("", "", offset_minutes, zone_name)[2]
        folder = demo.directory if settings.config.demo_mode else settings.data
        data = annual(library()._camera_rows(camera), year, zone, folder, settings.config.name, camera)
        return Response(data, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="blinkybird-{year}.pdf"'})
