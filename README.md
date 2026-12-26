[עברית](README.he.md)

# Photo Sorter – MCP Server

A Python MCP server that sorts photos and videos from an input folder into folders organized by the date they were taken.
Everything runs locally: no external API, no cost, and the server does not upload your files anywhere.

https://github.com/user-attachments/assets/4328e75e-b0e4-41e8-931e-6e8a452b3d2f

## The problem

Photos pile up in a single folder (from the phone, from WhatsApp) with no order. The server gives Claude tools to sort them safely: first a preview, then the actual move only after approval, with the option to undo.

## How to use

1. Put photos in an input folder.
2. Tell Claude: "Sort the photos in the folder ... by month" (or "by events").
3. Claude shows a preview of what will happen. No file is moved.
4. Approve, and the files are moved.
5. You can undo: "Undo the last sort".

## Sorting modes

Folder names are created in Hebrew.

**By month (default):** `תמונות/2026/11-נובמבר/`

**By events:**
- Files are ordered by the time they were taken.
- A gap smaller than the threshold (default 6 hours, parameter `gap_hours`) means the same event. A larger gap starts a new event.
- The folder is named after the start of the event: `2026-11-07_אירוע (42 תמונות)` ("event, 42 photos"), inside the year and month folders.
- An event with fewer than 3 files does not get its own folder and goes into the month folder.
- For a trip lasting several days, raising the threshold to 12 hours is recommended.

**Calendar:** `calendar="gregorian"` (default) or `"hebrew"` (Hebrew date, for example `תשפ״ו/06-שבט`).

## Tools

| Tool | What it does |
|---|---|
| `preview_sort(folder, mode, gap_hours, calendar)` | Preview: what will be moved where. Moves nothing, and saves the plan. |
| `apply_sort(folder, mode, gap_hours, calendar)` | Carries out exactly the plan that was shown, and saves a log. Refuses without a matching preview. |
| `undo_last()` | Moves everything back according to the log, and removes folders that became empty. |
| `rename_event(old_name, new_name)` | Renames an existing event folder. |

### Usage examples

| Tool | What to tell Claude |
|---|---|
| `preview_sort` | "Show me a preview of sorting the folder `...` by events" |
| `apply_sort` | "Approved, go ahead" (only after a preview) |
| `undo_last` | "Undo the last sort" |
| `rename_event` | "Rename the event of 10.8.2025 to 'Winter trip'" |

Optional parameters can be requested in plain words: "with a 12-hour gap" (`gap_hours`) or "using the Hebrew date" (`calendar`).

## Safety rules

- Nothing moves without a preview and approval.
- No overwriting: if a file with the same name exists at the destination, a number is added (`IMG_1_2.jpg`).
- Date source: EXIF capture time (or video metadata), then a date in the file name, then the file's modification date. Files that used the last option are listed in the preview under `used_file_date_fallback`.
- A file with no reasonable date (for example 1980) goes to the `לבדיקה` ("to check") folder.
- Files that are not photos or videos are not touched.
- Path restriction: the server works only on folders within `ALLOWED_INPUT_ROOTS`. Any other path is rejected with `FOLDER_NOT_ALLOWED`.
- Errors are returned in a fixed structure: `ok / error.code / hint`.
- Result size is limited to avoid flooding the context.

## Installation

Requirements: Python 3.10 or later.

```
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
```

This installs all dependencies from `pyproject.toml` (including `pytest` for tests).
Alternative, without installing the project itself: `pip install -r requirements.txt`.

## Configuration

Settings are read from environment variables, so the code contains no personal paths:

| Variable | Meaning | Default |
|---|---|---|
| `PHOTO_OUTPUT_ROOT` | Where sorted files go | `~\Pictures\SortedPhotos` |
| `PHOTO_ALLOWED_INPUTS` | Allowed input folders (separate several paths with `;`) | `~\Pictures` |

In Claude Desktop, set them in the server's `env` block (see the example below).
For the Inspector, run `$env:PHOTO_ALLOWED_INPUTS="..."` in PowerShell first.

## Testing with MCP Inspector

```
npx @modelcontextprotocol/inspector .\.venv\Scripts\python.exe main.py
```

In the Inspector: Connect → Tools → List Tools → `preview_sort`. (Requires Node.js.)

## Connecting to Claude Desktop

Add the following to `claude_desktop_config.json` under `mcpServers`.
A ready-to-copy example file: [`claude_desktop_config.example.json`](claude_desktop_config.example.json).

```json
{
  "mcpServers": {
    "photo-sorter": {
      "command": "C:\\path\\to\\project\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\project\\main.py"],
      "env": {
        "PHOTO_OUTPUT_ROOT": "C:\\path\\to\\output",
        "PHOTO_ALLOWED_INPUTS": "C:\\path\\to\\input1;C:\\path\\to\\input2"
      }
    }
  }
}
```

- Use the `python.exe` inside `.venv`, so the libraries are found.
- The file location depends on the installation: `%APPDATA%\Claude`, or the `Packages` or `Claude-Data` folder under `%LOCALAPPDATA%`.
- After saving, quit Claude Desktop completely (Quit from the icon near the clock) and reopen it.

Example:

> Show me a preview of sorting the folder `C:\Users\1\Pictures\input` by events

After reviewing the result:

> Approved, go ahead

## Automated tests

The logic in `sorter.py` is tested with `pytest`. Tests run on temporary folders and do not touch real photos.

```
python -m pytest -v
```

The tests cover: reading a date from a file name, rejecting unreasonable dates, folder names (Gregorian month and Hebrew year), overwrite prevention, grouping into events by time gap, sorting and undo, and path restriction (including a bypass attempt using `..`).

## Project structure

```
main.py               ← server and tool definitions
sorter.py             ← logic: dates, plan building, moving and undo
tests/test_sorter.py  ← automated tests (pytest)
requirements.txt      ← required libraries
sort_log.json, pending_plan.json   ← created automatically (undo log, pending plan)
```

## Limitations

- The server relies on the capture date in the file. If the camera clock was wrong, the sorting will reflect the wrong date.
- HEIC photos (iPhone) are not currently supported.
- With the Hebrew calendar, the day changes at midnight rather than at sunset, so a photo from Friday night may be recorded under the previous Hebrew day.
- There is no AI recognition of photo content. It could be added in the future.
