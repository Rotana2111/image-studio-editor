# Changelog — AI Image Studio

## v2.0.0 (2026-12-27) — Complete AI Image Editing Studio Upgrade

### UI/UX Redesign
- Upgraded to a 15-module creative studio sidebar: **Dashboard, AI Image Editor, Text to Image, Image to Image, Background Studio, Object Removal, AI Inpainting, Image Enhancement, AI Upscaling, Image Variations, Templates & Batch, Projects, AI Model Manager, History, Settings**.
- Added 4-panel **AI Image Editor** with interactive Pan/Zoom/Fit/Fullscreen (`F11`), Before/After split slider, Selection tool, Mask Brush/Eraser with size & softness controls, Layers inspector, AI Prompt tab, Reference Images tab, and bottom Version History strip.
- Added collapsible bottom **Processing Queue Dock** with live progress and task cancellation.
- Added global **Drag & Drop** for both folders and individual images.

### AI & Image Processing Engines
- **AI Model Manager** (`app/ai/model_manager.py`): Central registry with license info, compatibility checks, disk space verification, explicit download confirmation, local `.onnx` installation, LRU ONNX session caching, and safe RAM/VRAM unloading.
- **Object Removal, Inpainting & Outpainting** (`app/ai/inpainting.py`): Interactive mask painting backed by LaMa ONNX (optional) + built-in multi-scale OpenCV Telea/Navier-Stokes + feathered seamless blending, plus canvas Outpainting.
- **Image Enhancement Suite** (`app/ai/enhancer.py`): Auto White Balance, Exposure, Contrast, Saturation, Vibrance, Temperature, CLAHE Clarity, Sharpen, Denoise, and OpenCV Haar Face-Region Adaptive Restoration.
- **AI Upscaling** (`app/ai/upscaler.py`): 2×/3×/4×/Custom resolution upscaling with tiled Real-ESRGAN ONNX support + detail-preserving Lanczos sharpening.
- **Generative AI, Reference Transfer & Variations** (`app/ai/generative_engine.py`): Local Reinhard CIE Lab Color Transfer, Histogram Style Transfer, Composition Blend, deterministic seeded Studio Variations, Prompt Enhancer, plus real pluggable backend support for Local Stable Diffusion WebUI (`--api`), Diffusers, and OpenAI-compatible Image APIs.
- **Non-Destructive Layer Engine** (`app/processing/layer_engine.py`): Multi-layer compositing (`Normal`, `Multiply`, `Screen`, `Overlay`), per-layer opacity, visibility, masks, transforms (Rotate, Flip, Crop), Undo/Redo, and Version Snapshots.

### Performance, Projects, Export & Deployment
- Added **Fast / Balanced / High-Quality** modes with automatic hardware recommendation and live VRAM/RAM telemetry.
- Organized persistent storage under `AIImageStudio/{Projects,OriginalImages,GeneratedImages,Exports,Models,Cache,Logs,Settings}/` with automatic migration from v1 `BatchImageStudio`.
- Added **Save As, Rename, Duplicate, 60s Autosave, Version Snapshots & Restore**, and portable **`.aisproj` Project Import/Export**.
- Added interactive **Export Image Dialog** with live preview, custom resolution, quality, PNG compression, and estimated file size.
- Built standalone **`AIImageStudio.exe`** with Windows version metadata, portable ZIP distribution, Inno Setup `installer.iss`, and `BUILD_GUIDE.md`.

---

## v1.0.0 (2026-12-06) — Initial Batch Image Studio Release
- Batch Background Removal (`u2netp.onnx` + ONNX/rembg/GrabCut), Background Template Studio, Batch Resize & Crop, PNG/SVG Logo Studio, Reorderable Batch Pipeline, SQLite Persistence, Checkpoint Resume, and `BatchImageStudio.exe`.
