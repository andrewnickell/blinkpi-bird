"""Species watchlist and journal notes, kept separately in each journal."""
import json
from pathlib import Path

from fastapi import HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .library import _bounds, _name_key

CATALOG = {_name_key(bird["name"]) for bird in
           json.loads((Path(__file__).parent / "static/field-guide.json").read_text(encoding="utf-8"))}

class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    species: str = Field(min_length=1, max_length=240)
    note: str | None = Field(default=None, max_length=4000)
    favorite: StrictBool | None = None


def watchlist(store):
    return {row["species"] for row in store.rows("SELECT species FROM field_guide WHERE favorite=1")}


def activity(journal, key, camera="", offset_minutes=0, zone_name=""):
    """One encounter per recording even when both models identified the bird."""
    _, _, zone = _bounds("", "", offset_minutes, zone_name)
    months = [0] * 12
    for row in journal._camera_rows(camera):
        if row["timestamp"] and any(_name_key(obs["name"]) == key for obs in row["observations"]):
            months[row["timestamp"].astimezone(zone).month - 1] += 1
    return months


def install_guide(app, active_store, library):
    @app.get("/api/guide")
    def read_guide(request: Request, species: str = Query("", max_length=240), camera: str = "",
                   offset_minutes: int = Query(0, ge=-840, le=840), zone_name: str = Query("", max_length=100)):
        if not species:
            return {"watched": sorted(watchlist(active_store()))}
        journal = library()
        key = _name_key(species)
        months = activity(journal, key, camera, offset_minutes, zone_name)
        rows = journal.store.rows("SELECT note,favorite FROM field_guide WHERE species=?", (key,))
        data = {"key": key, "monthly": months, "favorite": bool(rows and rows[0]["favorite"])}
        if getattr(request.state, "role", None) != "viewer":
            data["note"] = rows[0]["note"] if rows else ""
        return data

    @app.put("/api/guide")
    def edit_guide(request: Request, entry: Entry):
        if getattr(request.state, "role", None) == "viewer":
            raise HTTPException(403, "Only the owner can edit the field guide")
        journal = library()
        key = _name_key(entry.species)
        if not key or (entry.note is None and entry.favorite is None):
            raise HTTPException(422, "Choose a species and a note or watchlist setting")
        if key not in CATALOG and not any(_name_key(obs["name"]) == key for row in journal._camera_rows("") for obs in row["observations"]):
            raise HTTPException(404, "This species is no longer in the journal")
        # Save the two controls independently so a star never overwrites a note.
        journal.store.execute("""
            INSERT INTO field_guide(species,note,favorite) VALUES (?,COALESCE(?,''),COALESCE(?,0))
            ON CONFLICT(species) DO UPDATE SET note=COALESCE(?,note), favorite=COALESCE(?,favorite)
        """, (key, entry.note, entry.favorite, entry.note, entry.favorite))
        return {"saved": True}
