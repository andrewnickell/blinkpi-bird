"""CPU-only quantized TFLite classification; never invents a prediction."""
import importlib.util
from pathlib import Path

import numpy as np
from PIL import Image


class Classifier:
    def __init__(self):
        self.key = None
        self.interpreter = None
        self.labels = []
        self.last_evidence = {}

    def unload(self):
        self.interpreter, self.key = None, None

    @staticmethod
    def runtime_available():
        try:
            return importlib.util.find_spec("tflite_runtime") is not None or importlib.util.find_spec("ai_edge_litert") is not None
        except ModuleNotFoundError:
            return False

    def load(self, model: Path, labels: Path):
        key = (str(model), model.stat().st_mtime_ns, str(labels), labels.stat().st_mtime_ns)
        if key == self.key:
            return
        try:
            from tflite_runtime.interpreter import Interpreter
        except ImportError:
            try:
                from ai_edge_litert.interpreter import Interpreter
            except ImportError as exc:
                raise RuntimeError("Install a compatible TFLite runtime on the Pi; see README") from exc
        interpreter = Interpreter(model_path=str(model), num_threads=2)
        interpreter.allocate_tensors()
        lines = labels.read_text(encoding="utf-8").splitlines()
        # Coral labels use a zero-based numeric prefix; preserve exact model ordering.
        self.labels = [line.split(maxsplit=1)[1] if line.split(maxsplit=1)[0].isdigit() else line for line in lines if line.strip()]
        output_count = int(interpreter.get_output_details()[0]["shape"][-1])
        if len(self.labels) != output_count:
            raise ValueError(f"Model outputs {output_count} classes but labels contain {len(self.labels)}")
        self.interpreter, self.key = interpreter, key

    def predict(self, images, crop):
        self.last_evidence = {}
        interpreter = self.interpreter
        inp = interpreter.get_input_details()[0]
        out = interpreter.get_output_details()[0]
        _, height, width, channels = inp["shape"]
        if channels != 3 or inp["dtype"] != np.uint8:
            raise ValueError("This adapter expects a uint8 RGB classification model")
        scores = []
        for image in images:
            w, h = image.size
            box = tuple(round(n * dim) for n, dim in zip(crop, (w, h, w, h)))
            if box[2] <= box[0] or box[3] <= box[1]:
                raise ValueError("Crop is smaller than one pixel")
            frame = image.crop(box).resize((int(width), int(height)), Image.Resampling.BILINEAR)
            tensor = np.asarray(frame.convert("RGB"), dtype=np.uint8)[None, ...]
            interpreter.set_tensor(inp["index"], tensor)
            interpreter.invoke()
            result = interpreter.get_tensor(out["index"])[0].astype(np.float32)
            if np.issubdtype(out["dtype"], np.integer):
                scale, zero = out["quantization"]
                if scale <= 0:
                    raise ValueError("Output tensor is missing quantization parameters")
                result = (result - zero) * scale
            scores.append(result)
        mean = np.mean(scores, axis=0)
        frames = []
        for result in scores:
            index = int(np.argmax(result))
            frames.append({'species': self.labels[index], 'confidence': round(float(result[index]), 5)})
        self.last_evidence = {'version': 1, 'kind': 'visual', 'frame_count': len(frames), 'frames': frames}
        return [{"species": self.labels[int(i)], "confidence": round(float(mean[i]), 5)} for i in np.argsort(mean)[-5:][::-1]]
