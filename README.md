# AI Image Studio v2.0

**AI Image Studio** is a native Windows desktop application (Python + PySide6 + ONNX Runtime + OpenCV + Pillow) combining a full **Non-Destructive AI Photo Editor** with **High-Speed Bulk Product Studio Automation**.

---

## Core Modules (15-Item Studio Sidebar)

1. **Dashboard** — Guided studio home, hardware & performance summary, quick tool launchers, recent projects, and one-click sample studio loader.
2. **AI Image Editor** — 4-panel non-destructive workspace with interactive **Pan / Zoom / Fit / Fullscreen (`F11`)**, **Before/After** split slider, **Brush / Eraser Masking**, **Selection & Crop**, **Rotate / Flip**, **Multi-Layer Stack** (`Normal`, `Multiply`, `Screen`, `Overlay`, opacity, visibility, layer masks, flatten), **Reference Images**, **AI Quick Actions**, and **Version History**.
3. **Text to Image** — Prompt editor with **Prompt Enhancer**, negative prompts, aspect ratio presets, seed management, batch count, and generation history (connects to Local Stable Diffusion WebUI `--api`, Diffusers, or OpenAI-compatible Image API).
4. **Image to Image** — Local offline **Reference Color/Style/Composition Transfer** (Reinhard Lab + Histogram matching) plus prompt-guided Generative Img2Img when connected to an SD backend.
5. **Background Studio** — Bundled offline **U2-Net AI** background removal (transparent PNG, alpha matting, edge refinement) + **Background Replacement** (solid, gradient, custom backdrops, drop shadow, batch apply).
6. **Object Removal** — Interactive mask brush with softness & undo to remove unwanted objects using **LaMa ONNX** (optional) or built-in multi-scale Telea/Navier-Stokes seamless inpainting.
7. **AI Inpainting** — Selective region fill/replacement and **Outpainting** canvas border expansion.
8. **Image Enhancement** — Auto White Balance, Exposure, Contrast, Saturation, Vibrance, Temperature, CLAHE Clarity, Sharpen, Denoise, and **Adaptive Face Restoration** (single + batch folder).
9. **AI Upscaling** — 2×, 3×, 4×, and custom resolution upscaling with tiled **Real-ESRGAN ONNX** support + detail-preserving Lanczos enhancement (single + batch folder).
10. **Image Variations** — Deterministic seeded studio lighting, color, and mood variations with optional color reference.
11. **Templates & Batch** — All-in-One reorderable Batch Workflow, Batch Resize & Crop presets, and Multi-Logo PNG/SVG Watermark Studio with checkpoint resume.
12. **Projects** — Full project lifecycle: Create, Open, Save, Save As, Rename, Duplicate, Autosave (60s), Version Snapshots & Restore, portable **`.aisproj` Import/Export**, and thumbnail gallery.
13. **AI Model Manager** — Manage installed ONNX weights, check GPU/CPU/VRAM compatibility & disk space, view model licenses, confirmation-gated downloads, install local `.onnx` files, and unload cached sessions to free memory.
14. **History** — Generated/edited versions browser + Batch Export History with JSON/CSV reports and ZIP bundling.
15. **Settings** — Hardware telemetry, **Fast / Balanced / High-Quality** performance modes, custom `AIImageStudio/` storage locations, generative AI backend config, and live logs.

---

## Quick Start

### Run from Source
```powershell
pip install -r requirements.txt
python main.py
```

### Run Standalone Windows App (No Python Required)
Extract `dist\AIImageStudio_v2.0.0_Portable_Win64.zip` and double-click **`AIImageStudio.exe`**.

See [BUILD_GUIDE.md](BUILD_GUIDE.md) for full Windows EXE packaging, Inno Setup installer compilation, GPU CUDA setup, and installation instructions for other PCs.

---

## Testing
```powershell
python -m pytest -v
```
