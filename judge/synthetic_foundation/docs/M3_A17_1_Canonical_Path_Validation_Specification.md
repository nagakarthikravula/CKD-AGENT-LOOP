# M3-A17.1 — Canonical Relative Path Validation Specification (`A17-F02`)

**Status:** Internal Synthetic Foundation Specification Only *(Not Approved Shared V5 URI Format)*  

## 1. Conservative Canonical Relative Path Format
Every synthetic relative path accepted by `judge_foundation/artifact_integrity.py::validate_safe_relative_path` must satisfy **all** of:
1. Strict ASCII `str` (`rel_path.isascii() == True`), non-empty.
2. Zero null bytes (`\x00`), control chars (`0x00–0x1F`, `0x7F`), percent signs (`%`), backslashes (`\`), or colons (`:`).
3. No leading `/`, no trailing `/`, and no empty segments (`//`).
4. Split on `/`: no segment may equal `.` or `..`, no leading/trailing spaces, and no trailing dot `.`.
5. Segment grammar: `\A[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z`.
6. Windows device-stem rejection (`con`, `prn`, `aux`, `nul`, `com1`–`com9`, `lpt1`–`lpt9`, case-insensitive, both bare and before the first `.` such as `CON.txt` or `COM1.bin`).

## 2. Deliberately Rejected Unsafe Forms
- Absolute POSIX/Windows (`/etc/passwd`, `C:/absolute.txt`), drive-relative (`C:relative.txt`), UNC (`\\server\share\x`), extended namespace (`\\?\C:\...`).
- URI schemes (`file:///...`, `file:example.txt`, `https:example.txt`), Windows Alternate Data Streams (`sample.txt:stream`, `folder/sample.txt:stream`).
- Percent-encoded (`%20`), non-ASCII (`café.txt`), traversal (`../`, `./`), reserved device extensions (`NUL.json`, `LPT1.txt`). Invalid inputs fail closed cleanly with `JF_PATH_SAFETY_FAILURE` (zero silent normalization).
