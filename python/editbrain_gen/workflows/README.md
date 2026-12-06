# Shipped ComfyUI workflows

API-format workflows editbrain sends to ComfyUI, each converted from one of ComfyUI's own workflow templates (the `comfyui-workflow-templates` packages, MIT license, Comfy Org) by `scripts/comfy/to_api.py`, which asks ComfyUI's front end to do the conversion. `../workflows.py` says how editbrain fills each one in, which model files it needs, and which cards run it.

| File | From template | Model and its license | Tested on |
| --- | --- | --- | --- |
| `sdxl_still.json` | `default` (ComfyUI's basic image workflow), set for SDXL at 1344×768, 30 steps | Stable Diffusion XL base 1.0, CreativeML Open RAIL++-M | NVIDIA TITAN RTX 24 GB: a still at 1344×768 in 27 s |
| `wan22_5b.json` | `video_wan2_2_5B_ti2v` | Wan 2.2 TI2V 5B, Apache 2.0 | NVIDIA TITAN RTX 24 GB (Turing): 2 s at 832×480 in 111 s |
| `ltx23_t2v.json` | `video_ltx2_3_t2v` | LTX-2.3 22B, LTX-2 Community License | NVIDIA TITAN RTX 24 GB with PyTorch 2.15: 2 s at 768×448 with sound in 158 s (out of memory with PyTorch 2.6) |
| `ltx23_i2v.json` | `video_ltx2_3_i2v` | LTX-2.3 22B, LTX-2 Community License | Through the same nodes as text to video; not run yet |

To remake one after ComfyUI's templates change: start ComfyUI, then run `scripts/comfy/to_api.py` with ComfyUI's own Python (see its docstring), and check the node ids `workflows.py` fills are still the same.
