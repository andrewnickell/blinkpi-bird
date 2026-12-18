"""Conservative, optional second pass for non-bird feeder visitors."""
import logging

from .classifier import Classifier
from .identification import accepted_models


# Match the first ImageNet label exactly. A squirrel monkey is not a squirrel.
GROUPS = {
    "fox squirrel": "Squirrel",
    "wood rabbit": "Rabbit", "Angora": "Rabbit", "hare": "Hare",
    "marmot": "Marmot", "skunk": "Skunk", "badger": "Badger", "weasel": "Weasel",
    "red fox": "Fox", "grey fox": "Fox", "kit fox": "Fox",
    "American black bear": "Bear", "brown bear": "Bear",
    "tabby": "Cat", "tiger cat": "Cat", "Persian cat": "Cat", "Siamese cat": "Cat", "Egyptian cat": "Cat",
}


def classify(settings, frames, crop, predictions, evidence):
    """Reuse decoded frames and release the second interpreter before audio runs."""
    cfg = settings.config
    if not cfg.wildlife_enabled:
        return predictions, evidence
    bird = dict(predictions=predictions, evidence=evidence, confidence=predictions[0]["confidence"])
    if accepted_models(bird, cfg.confidence_threshold)["visual"]:
        return predictions, evidence
    model = settings.resolve("models/wildlife.tflite")
    labels = settings.resolve("models/wildlife-labels.txt")
    if not model.is_file() or not labels.is_file():
        return predictions, evidence
    engine = Classifier()
    try:
        engine.load(model, labels)
        winner = engine.predict(frames[:3], crop)[0]
        label = winner["species"]
        group = GROUPS.get(label.partition(",")[0])
        threshold = max(.65, cfg.confidence_threshold)
        votes = engine.last_evidence["frames"]
        if (group and winner["confidence"] >= threshold and
                sum(v["species"] == label and v["confidence"] >= threshold for v in votes) >= 2):
            for vote in votes:
                if vote["species"] == label:
                    vote["species"] = group
            return [dict(winner, species=group)], dict(engine.last_evidence, wildlife_label=label)
    except (OSError, ValueError, RuntimeError):
        logging.getLogger(__name__).exception("Optional wildlife model failed, retaining bird results")
    finally:
        engine.unload()
    return predictions, evidence
