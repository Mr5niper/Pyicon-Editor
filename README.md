# PyIcon Creator & Editor

A full-featured, cross-platform icon creator and editor written in Python. Create, edit, and export multi-resolution Windows `.ico` files and Apple `.icns` files with full alpha transparency. Includes a compact ribbon-style toolbar, drawing tools, shapes, text, layers, canvas resizing, zoom/pan, quick actions, selection and move tools, and a robust CLI for automation and batch conversion.

- **License**: MIT
- **OS**: Windows, macOS, Linux (EXE/DLL icon extraction, copying to the system clipboard and the dark title bar are Windows-only)
- **Python**: 3.10+ for source use; the included Windows build script requires exactly **Python 3.13.12**

---

## GUI Overview & Controls
   The application features a streamlined, single-row ribbon toolbar at the top of the window, divided into logical groups from left to right.
<br>
<br>
**System Theme:**
<br>
<img width="1559" height="954" alt="image" src="https://github.com/user-attachments/assets/83eb2b7b-80fa-4095-9b25-2ae73dec7c35" />
<br>
<br>
**Light Theme:**
<br>
<img width="1560" height="953" alt="image" src="https://github.com/user-attachments/assets/163861ed-c0be-4f64-98ee-637ca9abee0b" />
<br>
<br>
**Dark Theme:**
<br>
<img width="1560" height="953" alt="image" src="https://github.com/user-attachments/assets/f3b03be4-e2d6-4660-b0dc-ae73980802b8" />
<br>
### 1. File Operations
- **New** (`Ctrl+N`, File menu): Start a blank transparent canvas, `1–4096` pixels per side (the app starts with `256 x 256`)
- **Open**: Load an existing image (`PNG`, `JPG`, `BMP`, `GIF`, `TIFF`, `WebP`, `ICO`). Opening a Windows executable (`.exe`) or library (`.dll`) will spawn a visual selector allowing you to choose which embedded icon to extract.

&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;**EXE/DLL Icon Selector:**
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;<br>
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;<img width="362" height="311" alt="image" src="https://github.com/user-attachments/assets/de9849fc-a39d-47a8-abf6-0bbf7d95cad7" />
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;<br>
<br>
- **Open Recent** (File menu): The last 5 opened files
- **Save**: Save the current composite canvas as a flat `PNG`
- **Export ICO**: Export a multi-resolution Windows icon with preview
- **Export ICNS**: Export a macOS icon using Pillow-based `.icns` export
- **Unsaved changes**: New, Open and Exit ask whether to save first

### 2. Drawing Tools
Select a tool to interact with the main canvas. The active tool button appears depressed.

- **Selection (S)**: Drag a rectangle to select an area. Like Paint, hovering over the selection shows the move cursor and dragging it moves the selected pixels; dragging anywhere else starts a new selection. Press `Esc` to clear
- **Move (V)**: Drag a selected area to a new location (the Selection tool can do this too). The floating selection preview and selection box move together, and switching to a drawing tool or pressing `Esc` commits the move to the canvas
- **Brush (B)**: Freehand drawing
- **Eraser (E)**: Erase pixels to full transparency
- **Fill (G)**: Flood-fill an area based on color similarity
- **Eyedropper (I)**: Click the canvas to pick an RGBA color; the Alpha slider follows the picked pixel. Like Paint, it then switches back to the tool you were using before
- **Magic Eraser (M)**: Flood-fill an area with transparency
- **Text (T)**: Click on the canvas, enter text, and stamp it using a chosen font size
- **Shapes**:
  - **Line (L)**
  - **Rectangle (R)** — supports outline or filled mode
  - **Ellipse (C)** — supports outline or filled mode

### 3. Tool Settings & Sliders
- **Filled**: Toggle filled mode for Rectangle and Ellipse tools
- **Size**: Adjust stroke width for Brush, Eraser, and Shape tools
- **Color Box**: Open the system color picker
- **Alpha**: Set paint opacity from `0–255`. Brush, Fill, shapes and text replace pixels with the exact color and alpha (no blending), so Alpha 0 paints transparency
- **Tol (Tolerance)**: Adjust how aggressively Fill and Magic Eraser spread across similar colors

### 4. View Controls
- **Grid**: Toggle a 1px overlay grid, visible at `4x` zoom or higher
- **Fit**: Fit the canvas to the current window size
- **Reset**: Scroll back to the top-left of the canvas
- **Zoom Slider**: Set zoom level from `1x` to `16x`
- **Theme** (View menu): Light, Dark or System. In Dark, the window title bar is dark too (Windows 10 1809+ / 11)

### 5. Canvas Size
- **Drag the handles**: Small squares on the canvas's right edge, bottom edge and bottom-right corner. Drag one to make the canvas wider, taller or both; a dashed outline and the status bar show the new size until you release
- **Set it by numbers**: **Edit → Canvas Size...** (`Ctrl+W`) sets the width and height in pixels (1–4096), with an optional **Keep aspect ratio**
- By default the image stays at the top-left: new space is transparent and anything outside the new size is cropped (like Paint's handles)
- Tick **Scale the image to the new size** to stretch or shrink the picture instead; **Quality** is **Smooth** (Lanczos) or **Pixelated** (nearest neighbor, keeps hard pixel edges)
- Resizing applies to every layer and can be undone

### 6. Layers Panel
The panel on the right of the canvas lists the layers, top layer first. Drawing tools work on the selected (active) layer.

- **Click** a layer to make it active; **double-click** to rename it
- **+ / −**: Add a layer above the active one / delete the active layer
- **▲ / ▼**: Move the active layer up or down
- **◉**: Show or hide the active layer (hidden layers are left out of Save and Export)
- Save PNG and the ICO/ICNS exports use all visible layers flattened together

### 7. Quick Actions (Edit menu)
- **Invert Colors**, **Grayscale**, **Flip Horizontal**, **Flip Vertical**: Apply to the active layer (transparency is kept)
- **Trim Transparent**: Crop the canvas to the visible (non-transparent) content of all visible layers
- **Make Background Transparent**: On the active layer, makes every pixel that exactly matches the most common corner color transparent

### Top Menu Bar
- **File**: New Canvas, Open Recent, Save, Export ICO, Export ICNS, Exit
- **Edit**: Undo/Redo, Copy, Paste, Quick Actions (Invert, Grayscale, Flip, Trim Transparent, Make Background Transparent), Canvas Size, Select All, Deselect
- **View**: Show Grid, Light/Dark/System theme
- **Help**: About

---

## Navigation & Shortcuts

### File
- **New**: `Ctrl+N`
- **Open**: `Ctrl+O`
- **Save PNG**: `Ctrl+S`
- **Export ICO**: `Ctrl+E`

### View / Navigation
- **Zoom**: `Ctrl + Mouse Wheel` (zooms around the mouse pointer)
- **Scroll**: `Mouse Wheel` (vertical), `Shift + Mouse Wheel` (horizontal)
- **Pan**: `Middle Mouse Button Drag` or hold `Space + Left Drag`
- **Fit to Window**: `F`

### Edit
- **Undo**: `Ctrl+Z`
- **Redo**: `Ctrl+Y` or `Ctrl+Shift+Z`
- **Copy**: `Ctrl+C`
- **Paste**: `Ctrl+V`
- **Select All**: `Ctrl+A`
- **Canvas Size**: `Ctrl+W`
- Ctrl shortcuts also work with Caps Lock on
- Undo history keeps the last 50 steps (fewer for very large images, to stay under about 512 MB)
- **Clear Selection / Deselect / Commit Move**: `Esc`
- **Delete Selected Area**: `Delete`

### Tool Shortcuts
- **Selection**: `S`
- **Move**: `V`
- **Brush**: `B`
- **Eraser**: `E`
- **Fill**: `G`
- **Eyedropper**: `I`
- **Magic Eraser**: `M`
- **Text**: `T`
- **Line**: `L`
- **Rectangle**: `R`
- **Ellipse**: `C`

---

## Selection and Move Behavior

The editor supports rectangular selection and moving selected pixels as a floating selection.

- Draw a selection using the **Selection** tool (or use `Ctrl+A` to Select All)
- Copy the selection using `Ctrl+C` and paste it as a floating selection with `Ctrl+V`; pasting switches to the **Selection** tool so you can drag the pasted image into place
- Drag inside the selected region with the **Selection** tool (the cursor shows move arrows) or the **Move** tool to reposition it
- The moved selection preview and the visible selection box stay aligned while dragging
- Press `Esc`, start a new selection, or switch to a drawing tool to commit the moved selection back onto the active layer
- Press `Delete` to clear the selected area to transparency (on a floating selection, `Delete` discards it)
- The selection covers every pixel inside the box, including the row and column under the end point

### Clipboard
- On Windows, `Ctrl+C` puts the selection on the system clipboard as PNG (keeps transparency) and as a bitmap (for older apps such as classic Paint)
- `Ctrl+V` pastes an image copied in another app, or an image file copied in File Explorer; if the system clipboard has no image, it pastes the last selection copied in the editor. A PNG on the clipboard is used first, so transparency is kept
- A pasted or moved selection replaces the pixels where it is placed, alpha included (it does not blend)

---

## Export Details

### ICO Export
- Live preview of generated sizes before saving
- Sizes `256, 128, 64, 48, 32, 24, 16`; each is resized with Lanczos, keeping the aspect ratio and centering the image on a transparent square
- The ICO format stores sizes up to `256 x 256`; larger sizes (for example from `--sizes` in the CLI) are left out
- Optional export of a companion PNG set in a sibling folder named `<icon name>_png`

### ICNS Export
- Live preview of generated sizes before saving (smaller thumbnails than the ICO preview)
- Standard macOS export sizes such as `1024, 512, 256, 128, 64, 32, 16`
- `.icns` export is handled through Pillow by saving from the largest prepared square RGBA image
- No `icnsutil` dependency is required; the only runtime dependency is `Pillow`

---

## Supported Input Formats

The editor can open the following formats:

- `.png`
- `.jpg`
- `.jpeg`
- `.bmp`
- `.gif`
- `.tif`
- `.tiff`
- `.webp`
- `.ico`
- `.exe` (Windows icon resource extraction)
- `.dll` (Windows icon resource extraction)

Loaded images are converted to RGBA automatically. Images larger than `3072` pixels on a side are scaled down (keeping the aspect ratio) for responsive editing.

---

## CLI (Command Line)

Run the program in CLI mode for automation or batch conversion.

### Single Export
```bash
python icon_editor/main.py --cli --input path/to/image.png --output out/icon.ico --sizes 16,24,32,48,64,128,256 --resample lanczos --export-pngs
```

### Batch Export

```bash
python icon_editor/main.py --cli --input-dir ./images --pattern "*.png" --out-dir ./out --sizes 16,32,48,256 --resample lanczos --export-pngs
```

### CLI Notes
- `--cli` enables command-line mode
- Use `--input` and `--output` for a single export
- Use `--input-dir` for batch export; it searches subfolders too
- `--pattern` picks the batch input files (default `*.png`)
- `--out-dir` sets the batch output folder (default `<input-dir>/ico_output`)
- `--sizes` accepts comma-separated icon sizes (default `16,24,32,48,64,128,256`; sizes above `256` are not stored in `.ico` files)
- `--resample` accepts (default `lanczos`):
  - `nearest`
  - `bilinear`
  - `bicubic`
  - `lanczos`
- `--no-aspect` disables aspect-ratio preservation
- `--export-pngs` also writes a PNG set for each generated size
- `--max-dim` controls automatic downscaling for large source images in CLI mode (default `3072`)

---

## Building the Application

This project can be packaged as a standalone desktop application using PyInstaller.

### Windows (Automated)

Use the included batch script:

```bat
BUILD_EXE.bat
```

What the script does:

1. Checks for **exactly Python 3.13.12** (through the `py` launcher, so Python doesn't need to be on `PATH`, or `python` on `PATH`)
2. Creates a fresh virtual environment in `.venv`
3. Activates the virtual environment
4. Upgrades `pip`, `setuptools`, and `wheel`
5. Installs dependencies from `requirements.txt`
6. Installs PyInstaller
7. Builds the application using `icon_editor.spec`

Important notes:

- The script requires **Python 3.13.12**
- If the wrong version is installed, it opens the official Python download page for that required version
- The build output is written to the `dist/` folder as `Pyicon Editor.exe` (a single file of about 13 MB)

### macOS / Linux (Manual)

On macOS and Linux, build from a terminal:

1. Create a virtual environment:

```bash
python3 -m venv .venv
```

2. Activate it:

```bash
source .venv/bin/activate
```

3. Install dependencies:

```bash
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
python -m pip install pyinstaller
```

4. Build with PyInstaller:

```bash
pyinstaller --clean --noconfirm icon_editor.spec
```

5. Check the output in the `dist/` folder

### Build Output by Platform

PyInstaller output depends on the operating system:

- **Windows**: standalone `.exe`
- **macOS**: `.app` bundle
- **Linux**: native executable/build output appropriate to the platform

### Spec File Notes

The application is built from `icon_editor.spec`. The spec file:

- uses `icon_editor/main.py` as the entry point
- includes `icon.ico` as bundled data
- collects Pillow submodules automatically
- includes hidden imports for several `tkinter` modules
- sets the packaged application name to **Pyicon Editor**

### Example Manual Build Workflow

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
python -m pip install pyinstaller
pyinstaller --clean --noconfirm icon_editor.spec
```

---

## Requirements

Runtime dependencies (`requirements.txt`):

```txt
Pillow>=10.0,<11
```

PyInstaller is only needed to build the executable; `BUILD_EXE.bat` installs it.

---

## Running the Tests

The tests use Python's built-in `unittest` (no extra packages). From the project root:

```bash
python -m unittest discover tests
```

The canvas and window tests open a hidden Tk window and are skipped when no display is available.

---

## Project Notes

- The app uses `tkinter` for the GUI and Pillow for image processing
- Theme preference and recent files are stored in `.icon_editor_config.json` in your home folder
- The project is licensed under the MIT License
- Third-party notices for Python/tkinter and Pillow are included in `NOTICE`

---
