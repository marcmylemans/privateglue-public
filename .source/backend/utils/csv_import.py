"""Read the CSV file of a device import, whatever program made it.

Excel saves CSV files with semicolons where a comma is the decimal sign (Belgium, the
Netherlands, Germany, France) and often in the Windows character set instead of UTF-8.
"""
import csv
import io

_SEPARATORS = ",;\t"
_MAX_CELL = 1024 * 1024


class CsvError(ValueError):
    """A file that cannot be imported. The message is meant for people."""


def decode(raw):
    """The text of an uploaded file. UTF-16 is only tried when the file says so: almost any
    file with an even length can be read as UTF-16, with nonsense as the result."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp1252", "latin-1")
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise CsvError("Could not read the CSV file. Save it as UTF-8 and try again.")


def _separator(header):
    """The separator the header line uses most, not counting what is inside quotes."""
    counts, quoted = dict.fromkeys(_SEPARATORS, 0), False
    for char in header:
        if char == '"':
            quoted = not quoted
        elif char in counts and not quoted:
            counts[char] += 1
    return max(_SEPARATORS, key=counts.get)


def read(text):
    """(column names, rows). Rows are dicts with trimmed text; an empty cell is None."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\n")
    first, _, rest = text.partition("\n")
    separator = None
    if first.lower().startswith("sep=") and len(first) == 5:   # a line only Excel reads
        separator, text = first[4], rest
    elif not first.strip():
        raise CsvError("This file is empty.")
    separator = separator or _separator(text.partition("\n")[0])
    previous = csv.field_size_limit(_MAX_CELL)
    try:
        reader = csv.reader(io.StringIO(text), delimiter=separator)
        headers = [h.strip() for h in next(reader, [])]
        if not any(headers):
            raise CsvError("This file is empty.")
        rows = [{name: (cell.strip() or None) for name, cell in zip(headers, cells)}
                for cells in reader if any(cell.strip() for cell in cells)]
    except csv.Error:
        raise CsvError("This file is not a valid CSV file.")
    finally:
        csv.field_size_limit(previous)
    return headers, rows
