import os
import warnings

# Set before fastembed / huggingface_hub / tqdm get imported anywhere in the tree.
# Keeps Rich Progress rendering clean. Users can opt back in with HF_HUB_DISABLE_PROGRESS_BARS=0.
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TQDM_DISABLE", "1")

# Suppress the "Cannot enable progress bars: HF_HUB_DISABLE_PROGRESS_BARS=1" warning
# that huggingface_hub emits internally whenever our own code (or fastembed) calls
# `tqdm.tqdm(...)` on a downloaded artifact — we know, that's the whole point.
warnings.filterwarnings(
    "ignore",
    message="Cannot enable progress bars.*HF_HUB_DISABLE_PROGRESS_BARS.*",
    category=UserWarning,
)

__version__ = "0.1.0"
