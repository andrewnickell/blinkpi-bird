"""Install the optional quantized CPU ImageNet model from the same pinned Coral release."""
if __package__:
    from .download_model import download
else:
    from download_model import download


ASSETS = {
    "mobilenet_v2_1.0_224_quant.tflite": ("wildlife.tflite", "03533c32dacc1456ff3fe951ebdd5b967ce9e6a0"),
    "imagenet_labels.txt": ("wildlife-labels.txt", "0f975ffd415baaea2267b4363717daff56451ad0"),
}

if __name__ == "__main__":
    download(assets=ASSETS)
