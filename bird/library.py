"""Journal-wide discovery, recap, and search without another inference workload.

The compact metadata index is rebuilt only when the journal revision changes.
Hydration is batched; returned video/audio evidence comes from Store.serialize so
the same identification rules govern titles, discoveries, and search results.
"""
import hashlib
import json
import re
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from .identification import accepted_models, identify, is_wildlife


def _common(name):
    match = re.search(r"\(([^)]+)\)$", name or "")
    return match.group(1) if match else name or ""


def _name_key(name):
    return _common(name).strip().casefold()


def _timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)
    except (ValueError, TypeError, AttributeError):
        return None


def _bounds(day_from, day_to, offset_minutes, zone_name=""):
    if not isinstance(offset_minutes, int) or not -840 <= offset_minutes <= 840:
        raise ValueError("Timezone offset must be between -840 and 840 minutes")
    zone = timezone(timedelta(minutes=-offset_minutes))
    if zone_name:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            zone = ZoneInfo(zone_name)
        except (ValueError, ZoneInfoNotFoundError):
            pass  # Fixed offset fallback for hosts without timezone data.
    try:
        start_day = date.fromisoformat(day_from) if day_from else None
        end_day = date.fromisoformat(day_to) if day_to else None
    except (ValueError, TypeError) as exc:
        raise ValueError("Dates must use YYYY-MM-DD") from exc
    if start_day and end_day and start_day > end_day:
        raise ValueError("The start date must not follow the end date")
    start = datetime.combine(start_day, datetime.min.time(), zone).astimezone(timezone.utc) if start_day else None
    end = datetime.combine(end_day + timedelta(days=1), datetime.min.time(), zone).astimezone(timezone.utc) if end_day else None
    return start, end, zone


class Library:
    def __init__(self, store, visual_threshold=.65, audio_threshold=.8):
        self.store = store
        self.visual_threshold = visual_threshold
        self.audio_threshold = audio_threshold
        self._version = None
        self._index = []
        self._discoveries = []
        self._first_by_visit = {}
        self._lock = threading.RLock()

    def _serialize(self, rows):
        if hasattr(self.store, "serialize"):
            return self.store.serialize(rows, self.visual_threshold, self.audio_threshold)
        # Compatibility while older journals/apps migrate to Store.serialize.
        identities = [row["id"] for row in rows]
        if not identities:
            return []
        placeholders = ",".join("?" for _ in identities)
        audio = {row["visit_id"]: row for row in self.store.rows(f"SELECT * FROM audio_jobs WHERE visit_id IN ({placeholders})", identities)}
        labels = {row["visit_id"]: row["species"] for row in self.store.rows(f"SELECT * FROM clip_labels WHERE visit_id IN ({placeholders})", identities)}
        result = []
        for raw in rows:
            row = dict(raw)
            row["predictions"] = json.loads(row["predictions"]) if isinstance(row.get("predictions"), str) else row.get("predictions", [])
            row["demo"] = row["source"].startswith("demo:")
            row["audio_reference"] = row["source"] == "demo:birdnet-reference"
            if isinstance(row.get("evidence"), str):
                row["evidence"] = json.loads(row["evidence"])
            job = audio.get(row["id"])
            if job:
                job["detections"] = json.loads(job["detections"]) if isinstance(job["detections"], str) else job["detections"]
                if isinstance(job.get("evidence"), str):
                    job["evidence"] = json.loads(job["evidence"])
            row["audio"] = job
            row["name_override"] = labels.get(row["id"])
            row["identification"] = identify(row, self.visual_threshold, self.audio_threshold)
            row["display_species"] = row["identification"]["name"]
            row["wildlife"] = is_wildlife(row["display_species"])
            row["clip_url"] = f"/media/{row['id']}/clip"
            row["thumb_url"] = f"/media/{row['id']}/thumb" if row.get("thumb") else None
            result.append(row)
        return result

    def _observations(self, visit):
        """Return independently accepted Seen/Heard identities, including manual IDs."""
        if visit.get("dismissed"):
            return []
        observed = {}
        if not visit.get("audio_reference"):
            result = ({"name": visit["correction"], "confidence": None} if visit.get("correction")
                      else accepted_models(visit, self.visual_threshold, self.audio_threshold)["visual"])
            if result and not is_wildlife(result["name"]):
                observed[("visual", _name_key(result["name"]))] = {"name": result["name"], "source": "visual", "label": "Seen", "confidence": result.get("confidence")}
        if visit.get("name_override") and not is_wildlife(visit["name_override"]):
            name = visit["name_override"]
            observed[("audio", _name_key(name))] = {"name": name, "source": "audio", "label": "Heard", "confidence": None}
        else:
            for detection in (visit.get("audio") or {}).get("detections", []):
                audio = dict(visit.get("audio") or {}, detections=[detection])
                result = accepted_models(dict(visit, audio=audio), self.visual_threshold, self.audio_threshold)["audio"]
                if result:
                    key = ("audio", _name_key(result["name"]))
                    item = {"name": result["name"], "source": "audio", "label": "Heard", "confidence": result.get("confidence")}
                    if key not in observed or (item["confidence"] or 0) > (observed[key]["confidence"] or 0):
                        observed[key] = item
        return list(observed.values())

    def _revision(self):
        if hasattr(self.store, "revision"):
            return self.store.revision()
        # Older stores have no mutation revision. Rebuild rather than serve stale IDs.
        return object()

    def _refresh(self):
        with self._lock:
            self._rebuild()

    def _rebuild(self):
        version = (self._revision(), self.visual_threshold, self.audio_threshold)
        if version == self._version:
            return
        index = []
        last_id = ""
        while True:
            raw = self.store.rows("SELECT * FROM visits WHERE id>? ORDER BY id LIMIT 256", (last_id,))
            if not raw:
                break
            for visit in self._serialize(raw):
                observations = self._observations(visit)
                audio = visit.get("audio") or {}
                modalities = []
                if not visit.get("audio_reference"):
                    modalities.append("video")
                if visit.get("audio_reference") or audio.get("detections") or visit["identification"]["source"] == "audio":
                    modalities.append("audio")
                candidates = [p.get("species", "") for p in visit.get("predictions", [])[:1]]
                names = [item["name"] for item in observations]
                timestamp = _timestamp(visit["seen_at"])
                index.append({"id": visit["id"], "seen_at": visit["seen_at"], "timestamp": timestamp,
                    "camera": visit["camera"], "favorite": bool(visit.get("favorite", False)),
                    "needs_review": visit["identification"].get("needs_review", False),
                    "score": visit["identification"].get("confidence") or (1.0 if visit["identification"]["source"] == "manual" else 0),
                    "display_species": visit["display_species"], "observations": observations,
                    "wildlife": visit["wildlife"],
                    "modalities": modalities, "demo": visit.get("demo", False), "thumb": bool(visit.get("thumb")),
                    "search": " ".join([visit["display_species"], visit["camera"], *names, *candidates]).casefold()})
            last_id = raw[-1]["id"]
        index.sort(key=lambda row: (row["timestamp"] or datetime.min.replace(tzinfo=timezone.utc), row["id"]))
        first = {}
        for row in index:
            for item in row["observations"]:
                key = (item["source"], _name_key(item["name"]))
                if key not in first:
                    identity = hashlib.sha256((key[0] + "\0" + key[1]).encode()).hexdigest()
                    first[key] = dict(item, id=identity, first_seen=row["seen_at"], visit_id=row["id"], demo=row["demo"], camera=row["camera"])
        first_by_visit = defaultdict(list)
        for discovery in first.values():
            first_by_visit[discovery["visit_id"]].append(discovery)
        self._index, self._discoveries, self._first_by_visit, self._version = index, list(first.values()), dict(first_by_visit), version

    def _hydrate(self, entries):
        if not entries:
            return []
        identities = [entry["id"] for entry in entries]
        placeholders = ",".join("?" for _ in identities)
        rows = self._serialize(self.store.rows(f"SELECT * FROM visits WHERE id IN ({placeholders})", identities))
        by_id = {row["id"]: row for row in rows}
        result = []
        for entry in entries:
            if entry["id"] not in by_id:
                continue
            row = by_id[entry["id"]]
            row["first_species"] = bool(self._first_by_visit.get(row["id"]))
            row["discoveries"] = self._first_by_visit.get(row["id"], [])
            row["modalities"] = entry["modalities"]
            row["observations"] = entry["observations"]
            result.append(row)
        return result

    def _camera_rows(self, camera):
        self._refresh()
        return [row for row in self._index if row["camera"] == camera] if camera else self._index

    def discoveries(self, camera=""):
        self._refresh()
        return sorted((d for d in self._discoveries if not camera or d["camera"] == camera), key=lambda row: (_timestamp(row["first_seen"]) or datetime.min.replace(tzinfo=timezone.utc), row["id"]), reverse=True)

    def summary(self, day=None, offset_minutes=0, camera=""):
        _, _, zone = _bounds("", "", offset_minutes)
        selected_day = day or datetime.now(zone).date().isoformat()
        start, end, _ = _bounds(selected_day, selected_day, offset_minutes)
        rows = self._camera_rows(camera)
        return {"total": len(rows),
                "today": sum(bool(row["timestamp"] and start <= row["timestamp"] < end) for row in rows),
                "review": sum(row["needs_review"] for row in rows),
                "favorites": sum(row["favorite"] for row in rows)}

    def species(self, source="visual", camera=""):
        if source not in {"visual", "audio", "all"}:
            raise ValueError("Species source must be visual, audio, or all")
        rows = self._camera_rows(camera)
        collected = {}
        for row in rows:
            for item in row["observations"]:
                if source != "all" and item["source"] != source:
                    continue
                key = (item["source"], _name_key(item["name"]))
                if key not in collected:
                    collected[key] = dict(item, visits=0, first_seen=row["seen_at"], last_seen=row["seen_at"], visit_id=row["id"])
                collected[key]["visits"] += 1
                collected[key]["last_seen"] = row["seen_at"]
        return sorted(collected.values(), key=lambda item: (-item["visits"], item["name"].casefold(), item["source"]))

    def profile(self, species, camera=""):
        key = _name_key(species)
        history = []
        seen = heard = 0
        cameras = defaultdict(int)
        for row in self._camera_rows(camera):
            sources = {obs["source"] for obs in row["observations"] if _name_key(obs["name"]) == key}
            if not sources:
                continue
            seen += "visual" in sources
            heard += "audio" in sources
            cameras[row["camera"]] += 1
            history.append((row, sources))
        photos = [row for row, sources in history if "visual" in sources and row["thumb"]]
        photos.sort(key=lambda row: (row["favorite"], row["score"], row["seen_at"]), reverse=True)
        calls = [row for row, sources in reversed(history) if "audio" in sources]
        picks = {row["id"]: row for row in photos[:3] + calls[:3]}
        return {"seen": seen, "heard": heard, "visits": len(history), "cameras": cameras,
                "first": history[0][0]["seen_at"] if history else None,
                "last": history[-1][0]["seen_at"] if history else None,
                "highlights": self._hydrate(list(picks.values()))}

    def query(self, search="", modality="all", species="", camera="", date_from="", date_to="", offset_minutes=0,
              review=False, favorite=False, sort="newest", limit=60, offset=0, grouped=False):
        if modality not in {"all", "audio", "video", "both", "wildlife"}:
            raise ValueError("Modality must be all, audio, video, both, or wildlife")
        if sort not in {"newest", "oldest", "confidence", "species"}:
            raise ValueError("Sort must be newest, oldest, confidence, or species")
        if not isinstance(limit, int) or not 1 <= limit <= 200 or not isinstance(offset, int) or offset < 0:
            raise ValueError("Use a page size of 1–200 and a nonnegative offset")
        start, end, _ = _bounds(date_from, date_to, offset_minutes)
        self._refresh()
        search, species = search.strip().casefold(), species.strip().casefold()
        species_key = _name_key(species)
        rows = []
        members, previous = {}, {}
        for row in self._index:
            # Determine the run before filtering, so intervening species still end it.
            if grouped:
                key = _name_key(row["display_species"])
                stamp = row["timestamp"]
                last = previous.get(row["camera"])
                group = row["id"]
                if stamp and (row["wildlife"] or row["observations"]) and not row["needs_review"]:
                    if last and key == last[0] and (stamp - last[1]).total_seconds() <= 120:
                        group = last[2]
                    previous[row["camera"]] = (key, stamp, group)
                else:
                    previous.pop(row["camera"], None)
            names = [item["name"] for item in row["observations"]]
            if row["wildlife"]:
                names.append(row["display_species"])
            elif modality == "wildlife":
                continue
            if search and search not in row["search"]:
                continue
            if species and not any(species == name.casefold() or species_key == _name_key(name) for name in names):
                continue
            if camera and camera != row["camera"]:
                continue
            if modality == "both" and len(row["modalities"]) != 2:
                continue
            if modality in {"audio", "video"} and modality not in row["modalities"]:
                continue
            if review and not row["needs_review"] or favorite and not row["favorite"]:
                continue
            if (start and (not row["timestamp"] or row["timestamp"] < start)) or (end and (not row["timestamp"] or row["timestamp"] >= end)):
                continue
            if grouped:
                members.setdefault(group, []).append(row)
            else:
                rows.append(row)
        if grouped:
            runs = {}
            for clips in members.values():
                lead = clips[0] if sort == "oldest" else max(clips, key=lambda r: r["score"]) if sort == "confidence" else clips[-1]
                rows.append(lead)
                runs[lead["id"]] = [v["id"] for v in clips]
        moment = lambda row: row["timestamp"] or datetime.min.replace(tzinfo=timezone.utc)
        if sort == "species":
            rows.sort(key=lambda row: (row["display_species"].casefold(), moment(row), row["id"]))
        else:
            rows.sort(key=lambda row: ((row["score"] if sort == "confidence" else moment(row)), moment(row), row["id"]), reverse=sort != "oldest")
        facet_names = {}
        for row in self._index:
            if row["wildlife"]:
                facet_names[_name_key(row["display_species"])] = row["display_species"]
            for item in row["observations"]:
                key = _name_key(item["name"])
                if key not in facet_names or ("(" in item["name"] and "(" not in facet_names[key]):
                    facet_names[key] = item["name"]
        species_names = sorted(facet_names.values(), key=lambda name: _name_key(name))
        visits = self._hydrate(rows[offset:offset+limit])
        if grouped:
            for visit in visits:
                visit["recordings"] = runs[visit["id"]]
        return {"visits": visits, "total": len(rows), "limit": limit, "offset": offset,
                "has_more": offset + limit < len(rows), "facets": {"species": species_names, "cameras": sorted({row["camera"] for row in self._index}, key=str.casefold)},
                "modality_help": "Video means camera/image clips; audio means a sound detection or reference recording. A clip may match both."}

    def recap(self, day="", offset_minutes=0, camera="", zone_name=""):
        _, _, zone = _bounds("", "", offset_minutes, zone_name)
        selected_day = day or datetime.now(zone).date().isoformat()
        start, end, _ = _bounds(selected_day, selected_day, offset_minutes, zone_name)
        self._refresh()
        rows = [row for row in self._camera_rows(camera) if row["timestamp"] and start <= row["timestamp"] < end]
        new = [item for item in self.discoveries(camera) if (stamp := _timestamp(item["first_seen"])) and start <= stamp < end]
        species = {}
        for row in rows:
            for item in row["observations"]:
                key = (item["source"], _name_key(item["name"]))
                if key not in species:
                    species[key] = dict(item, count=0)
                species[key]["count"] += 1
        ranked = [row for row in rows if row["observations"] or row["favorite"]]
        ranked.sort(key=lambda row: (bool(self._first_by_visit.get(row["id"])), row["favorite"], row["score"], row["timestamp"]), reverse=True)
        if not ranked:
            ranked = sorted((row for row in rows if row["thumb"]), key=lambda row: row["timestamp"], reverse=True)
        return {"day": selected_day, "visits": len(rows), "species_count": len({_name_key(item["name"]) for item in species.values()}),
                "seen_species_count": sum(source == "visual" for source, _ in species), "heard_species_count": sum(source == "audio" for source, _ in species),
                "new_species": sorted(new, key=lambda item: item["name"].casefold()),
                "species": sorted(species.values(), key=lambda item: (-item["count"], item["name"].casefold(), item["source"])),
                "highlights": self._hydrate(ranked[:5]), "review_count": sum(row["needs_review"] for row in rows),
                "favorite_count": sum(row["favorite"] for row in rows), "audio_clips": sum("audio" in row["modalities"] for row in rows),
                "note": "One clip counts as one visit. Seen and Heard evidence stay distinct; highlights reuse archived clips."}
