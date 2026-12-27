# AI Image Studio — Build & Deployment Guide (Windows 10 / 11)

## 1. Development Setup (Python 3.11+)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Optional NVIDIA CUDA GPU Acceleration
```powershell
pip uninstall onnxruntime
pip install onnxruntime-gpu
```

### Run Automated Test Suite
```powershell
python -m pytest -v
```

---

## 2. Building the Standalone Windows EXE & Portable ZIP

Run the automated build script:
```powershell
python build_exe.py
```

This generates:
- **Standalone Executable Folder:** `dist\AIImageStudio\AIImageStudio.exe`
- **Portable Windows 64-bit ZIP:** `dist\AIImageStudio_v2.0.0_Portable_Win64.zip`

### Notes on AI Models & Portability
- The lightweight **U2-Net Portable** cutout model (`assets/models/u2netp.onnx`, ~4.6 MB, Apache-2.0) is bundled so AI background removal works offline immediately on any PC.
- Larger optional neural models (**U2-Net Full**, **IS-Net**, **LaMa Inpainting**, **Real-ESRGAN x4**) are intentionally kept **separate** from the EXE so the installer stays compact and respects model licensing.
- On any target PC, users open **AI Model Manager** inside the app to download optional models on demand (with explicit confirmation & disk-space verification) or import local `.onnx` files into their configured `AIImageStudio\Models\` folder.

---

## 3. Building the Windows Setup Installer (Optional — Inno Setup)

If [Inno Setup 6](https://jrsoftware.org/isinfo.php) (`iscc`) is installed:
```powershell
iscc installer.iss
```
Output installer: `dist\installer\AIImageStudio_Setup_v2.0.0_Win64.exe`

---

## 4. Installing on Another Windows PC (No Python Required)

1. Extract `AIImageStudio_v2.0.0_Portable_Win64.zip` anywhere (e.g., `C:\Apps\AIImageStudio\`).
2. Double-click **`AIImageStudio.exe`**.
3. User projects, original backups, generated images, exports, logs, and optional models are automatically stored outside temporary folders in:
   `%LOCALAPPDATA%\AIImageStudio\` (or configurable via **Settings → Workspace & Model Storage Directories**).
4. *(Optional)* To use **Text-to-Image** or **Prompt Image-to-Image**, either:
   - Start a local Stable Diffusion WebUI (`webui-user.bat --api` on `http://127.0.0.1:7860`), OR
   - Configure an OpenAI-compatible Image API in **Settings → Generative AI Backend**.
