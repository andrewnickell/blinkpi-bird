"""Clip naming with independent, corroborated seen/heard evidence."""
import json
import re


def is_wildlife(name):
    """Keep the same category after a user confirms or corrects a mammal name."""
    return (name or "").strip().casefold() in {
        "squirrel", "fox squirrel", "gray squirrel", "grey squirrel", "red squirrel", "chipmunk",
        "rabbit", "cottontail", "hare", "marmot", "skunk", "badger", "weasel", "fox", "bear",
        "cat", "dog", "raccoon", "deer", "opossum", "possum", "mouse", "rat", "groundhog",
    }


def _object(value):
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value or '{}')
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _aliases(name):
    parts = re.match(r'^(.*?)\s*\((.*?)\)\s*$', name or '')
    values = parts.groups() if parts else [name or '']
    return {re.sub(r'[^a-z0-9]', '', value.casefold()) for value in values if value}


def _visual_candidate(visit, threshold):
    predictions = visit.get('predictions') or []
    if isinstance(predictions, str):
        try:
            predictions = json.loads(predictions)
        except ValueError:
            predictions = []
    name = visit.get('species') or (predictions[0].get('species') if predictions else None)
    score = visit.get('confidence')
    evidence = _object(visit.get('evidence'))
    legacy = evidence.get('version') != 1
    frames = evidence.get('frames', [])
    support = sum(1 for frame in frames if _aliases(frame.get('species')) & _aliases(name)
                  and frame.get('confidence', 0) >= threshold)
    detail = {'source': 'visual', 'support': support, 'total': evidence.get('frame_count', len(frames)),
              'required': 2, 'single_window': False, 'legacy': legacy}
    valid = bool(name and name.lower() not in {'background', 'unknown', '__background__'}
                 and score is not None and score >= threshold)
    if valid and not legacy and support < 2:
        detail['reason'] = 'Needs at least two agreeing frames above the confidence threshold'
        valid = False
    return ({'name': name, 'source': 'visual', 'confidence': score, 'evidence': detail} if valid else None), detail


def _audio_candidate(visit, threshold):
    audio = visit.get('audio') or {}
    detections = audio.get('detections', [])
    if isinstance(detections, str):
        try:
            detections = json.loads(detections)
        except ValueError:
            detections = []
    evidence = _object(audio.get('evidence'))
    legacy = evidence.get('version') != 1
    accepted = []
    rejected = None
    for detection in detections:
        score = detection.get('confidence', 0)
        if score < threshold:
            continue
        key = detection.get('scientific_name') or detection.get('species', '').partition(' (')[0]
        record = evidence.get('species', {}).get(key, {})
        windows = record.get('windows', [])
        support = len({window['start_seconds'] for window in windows if window.get('confidence', 0) >= threshold}) if windows else record.get('support', 0)
        single = not legacy and support == 1 and score >= .95
        detail = {'source': 'audio', 'support': support, 'total': evidence.get('analyzed_windows', 0),
                  'required': 2, 'single_window': single, 'legacy': legacy}
        if legacy or support >= 2 or single:
            accepted.append({'name': detection['species'], 'source': 'audio', 'confidence': score,
                             'scientific_name': key, 'evidence': detail})
        else:
            detail['reason'] = 'Needs a second agreeing audio window, or a single window scoring at least 95%'
            rejected = detail
    return (max(accepted, key=lambda value: value['confidence']) if accepted else None), rejected


def accepted_models(visit, visual_threshold=.65, audio_threshold=.8):
    """Independently accepted model channels, without manual-title precedence."""
    return {'visual': _visual_candidate(visit, visual_threshold)[0],
            'audio': _audio_candidate(visit, audio_threshold)[0]}


def identify(visit, visual_threshold=.65, audio_threshold=.8):
    if visit.get('dismissed'):
        return {'name': 'No bird identified', 'source': 'manual', 'confidence': None,
                'grade': 'manual', 'label': 'Marked no bird', 'needs_review': False,
                'evidence': None, 'disagreement': None}
    visual, visual_detail = _visual_candidate(visit, visual_threshold)
    audio, audio_detail = _audio_candidate(visit, audio_threshold)
    disagreement = None
    if visual and audio and not is_wildlife(visual["name"]):
        audio_aliases = _aliases(audio['name']) | _aliases(audio.get('scientific_name'))
        if not _aliases(visual['name']) & audio_aliases:
            disagreement = {'visual_species': visual['name'], 'audio_species': audio['name'],
                            'message': 'Image and sound suggest different birds; the calling bird may be outside the frame.'}
    override = visit.get('name_override') or visit.get('correction')
    if override:
        return {'name': override, 'source': 'manual', 'confidence': None, 'grade': 'manual',
                'label': 'Identified by you', 'needs_review': False, 'evidence': None,
                'disagreement': disagreement}
    candidate = visual or audio
    if candidate:
        confidence = candidate['confidence']
        return {'name': candidate['name'], 'source': candidate['source'], 'confidence': confidence,
                'grade': 'high' if confidence >= .9 else 'likely',
                'label': 'High confidence' if confidence >= .9 else 'Likely',
                'needs_review': False, 'evidence': candidate['evidence'], 'disagreement': disagreement}
    reference = visit.get('audio_reference', False)
    background = visit.get('status') == 'no_bird'
    evidence = audio_detail or visual_detail
    return {'name': 'Birdsong listening test' if reference else 'No bird identified' if background else 'Unidentified visitor',
            'source': 'unidentified', 'confidence': None if background else visit.get('confidence'),
            'grade': 'reference' if reference else 'review',
            'label': 'Ready to analyze' if reference else 'No bird identified' if background else 'Needs review',
            'needs_review': not background and (visit.get('status') != 'archived' or bool(audio_detail)),
            'evidence': evidence, 'disagreement': disagreement}
