import json

import numpy as np

from bird.classifier import Classifier
from bird.identification import accepted_models, identify


def visual(frames, score=.85, name='Cyanocitta cristata (Blue Jay)'):
    return {'species': name, 'confidence': score, 'predictions': [], 'status': 'ready',
            'evidence': {'version': 1, 'kind': 'visual', 'frame_count': len(frames), 'frames': frames}}


def audio(score=.9, starts=(0,), name='Pica pica (Eurasian Magpie)'):
    return {'detections': [{'species': name, 'scientific_name': name.partition(' (')[0], 'confidence': score}],
            'evidence': {'version': 1, 'kind': 'audio', 'analyzed_windows': len(starts),
                'species': {name.partition(' (')[0]: {'support': len(starts),
                    'windows': [{'start_seconds': start, 'confidence': score} for start in starts]}}}}


def test_one_frame_spike_is_not_an_automatic_name():
    row = visual([{'species': 'Cyanocitta cristata (Blue Jay)', 'confidence': .99},
                  {'species': 'Northern Cardinal', 'confidence': .9},
                  {'species': 'Northern Cardinal', 'confidence': .9},
                  {'species': 'Northern Cardinal', 'confidence': .9}])
    result = identify(row)
    assert result['needs_review'] and result['name'] == 'Unidentified visitor'
    assert result['evidence']['support'] == 1
    row['evidence']['frames'][1] = {'species': 'Cyanocitta cristata (Blue Jay)', 'confidence': .8}
    result = identify(row)
    assert result['source'] == 'visual' and result['evidence']['support'] == 2


def test_audio_requires_independent_windows_or_explicit_high_single_window():
    result = identify({'audio': audio(.92)})
    assert result['source'] == 'unidentified'
    assert 'second agreeing' in result['evidence']['reason']
    repeated = identify({'audio': audio(.9, (0, 3))})
    assert repeated['source'] == 'audio' and repeated['evidence']['support'] == 2
    assert not repeated['evidence']['single_window']
    high = identify({'audio': audio(.97)})
    assert high['source'] == 'audio' and high['evidence']['single_window']
    # Repeated data from the same time is not a second independent window.
    duplicate = identify({'audio': audio(.92, (0, 0))})
    assert duplicate['source'] == 'unidentified'


def test_disagreement_is_visible_and_manual_override_still_wins():
    row = visual([{'species': 'Cyanocitta cristata (Blue Jay)', 'confidence': .93}] * 3, score=.93)
    row['audio'] = audio(.94, (0, 3))
    result = identify(row)
    assert result['source'] == 'visual'
    assert result['disagreement']['visual_species'] == 'Cyanocitta cristata (Blue Jay)'
    assert result['disagreement']['audio_species'] == 'Pica pica (Eurasian Magpie)'
    row['correction'] = 'Northern Cardinal'
    result = identify(row)
    assert result['source'] == 'manual' and result['name'] == 'Northern Cardinal'
    assert result['disagreement']


def test_matching_scientific_or_common_name_is_not_a_disagreement():
    row = visual([{'species': 'Pica pica (Eurasian Magpie)', 'confidence': .93}] * 3,
                 score=.93, name='Pica pica (Eurasian Magpie)')
    row['audio'] = audio(.96, name='Pica pica (Eurasian Magpie)')
    assert identify(row)['disagreement'] is None


def test_legacy_results_keep_existing_names_but_are_marked_as_legacy():
    row = {'species': 'Blue Jay', 'confidence': .9, 'evidence': '{}'}
    assert identify(row)['name'] == 'Blue Jay'
    assert identify(row)['evidence']['legacy']
    row['audio'] = {'detections': [{'species': 'Magpie', 'confidence': .99}], 'evidence': '{}'}
    assert accepted_models(row)['audio']['name'] == 'Magpie'


def test_json_evidence_and_per_source_thresholds_are_supported():
    row = visual([{'species': 'Cyanocitta cristata (Blue Jay)', 'confidence': .7}] * 2, score=.75)
    row['evidence'] = json.dumps(row['evidence'])
    assert identify(row, visual_threshold=.8)['source'] == 'unidentified'
    assert identify(row, visual_threshold=.65)['source'] == 'visual'


def test_classifier_records_actual_frame_votes_without_changing_predict_contract():
    from PIL import Image
    class Interpreter:
        def __init__(self): self.index = -1
        def get_input_details(self): return [{'shape': [1, 2, 2, 3], 'dtype': np.uint8, 'index': 0}]
        def get_output_details(self): return [{'dtype': np.float32, 'index': 1}]
        def set_tensor(self, *args): pass
        def invoke(self): self.index += 1
        def get_tensor(self, *args): return np.array([[.9, .1] if self.index < 2 else [.2, .8]], dtype=np.float32)
    model = Classifier()
    model.interpreter, model.labels = Interpreter(), ['Blue Jay', 'Cardinal']
    result = model.predict([Image.new('RGB', (4, 4)) for _ in range(3)], [0, 0, 1, 1])
    assert isinstance(result, list) and result[0]['species'] == 'Blue Jay'
    assert model.last_evidence['frame_count'] == 3
    assert [frame['species'] for frame in model.last_evidence['frames']] == ['Blue Jay', 'Blue Jay', 'Cardinal']


def test_fresh_audio_pass_does_not_reuse_old_window_votes(tmp_path, monkeypatch):
    import subprocess
    from bird.config import Settings
    from bird.pipeline import Pipeline
    from bird.store import Store
    settings = Settings(tmp_path)
    settings.save({'audio_enabled': True})
    store = Store(settings.data / 'birds.sqlite3')
    pipeline = Pipeline(settings, store)
    identity = 'd' * 64
    store.add((identity, 'test', 'Feeder', '2026-12-17', '2026-12-17'))
    store.execute("UPDATE visits SET status='ready'")
    old = audio(.9, (0, 3))['evidence']
    store.execute('INSERT INTO audio_jobs(visit_id,evidence) VALUES (?,?)', (identity, json.dumps(old)))
    for path in pipeline.audio.paths():
        path.parent.mkdir(exist_ok=True)
        path.touch()
    pipeline.audio.probe.sample = lambda: {'cpu_percent': 10, 'available_mb': 1024, 'temperature_c': 40}
    pipeline.audio.model.load = lambda *args: None
    pipeline.audio.model.predict = lambda *args: [{'species': 'Pica pica (Eurasian Magpie)', 'scientific_name': 'Pica pica', 'confidence': .9}]
    monkeypatch.setattr(Classifier, 'runtime_available', lambda: True)
    def run(command, **kwargs):
        result = json.dumps({'streams': [{'index': 1}], 'format': {'duration': 6}}).encode() if command[0] == 'ffprobe' else np.full(144000, .1, dtype='<f4').tobytes()
        return subprocess.CompletedProcess(command, 0, result, b'')
    monkeypatch.setattr('bird.audio.subprocess.run', run)
    pipeline.audio.step()
    row = store.visits()[0]
    assert row['audio']['evidence']['species']['Pica pica']['support'] == 1
    assert row['identification']['source'] == 'unidentified'
