"""Clip naming and confidence presentation without mixing seen/heard evidence."""


def identify(visit, visual_threshold=.65, audio_threshold=.8):
    override = visit.get('name_override') or visit.get('correction')
    reference = visit.get('audio_reference', False)
    if override:
        return {'name': override, 'source': 'manual', 'confidence': None, 'grade': 'manual',
                'label': 'Identified by you', 'needs_review': False}
    predictions = visit.get('predictions') or []
    candidate = visit.get('species') or (predictions[0].get('species') if predictions else None)
    score = visit.get('confidence')
    if candidate and candidate.lower() not in {'background', 'unknown', '__background__'} and score is not None and score >= visual_threshold:
        name, source, confidence = candidate, 'visual', score
    else:
        detections = (visit.get('audio') or {}).get('detections', [])
        candidates = [d for d in detections if d.get('confidence', 0) >= audio_threshold]
        if candidates:
            best = max(candidates, key=lambda d: d['confidence'])
            name, source, confidence = best['species'], 'audio', best['confidence']
        else:
            return {'name': 'Birdsong listening test' if reference else 'No bird identified' if visit.get('status') == 'no_bird' else 'Unidentified visitor',
                    'source': 'unidentified', 'confidence': None if visit.get('status') == 'no_bird' else visit.get('confidence'), 'grade': 'reference' if reference else 'review',
                    'label': 'Ready to analyze' if reference else 'No bird identified' if visit.get('status') == 'no_bird' else 'Needs review',
                    'needs_review': visit.get('status') != 'no_bird'}
    high = confidence >= .9
    return {'name': name, 'source': source, 'confidence': confidence,
            'grade': 'high' if high else 'likely', 'label': 'High confidence' if high else 'Likely',
            'needs_review': False}
