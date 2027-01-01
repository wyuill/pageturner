"""Text written to a CSV file that will be opened in Excel."""


def safe_row(row):
    """Excel takes text that begins with =, +, - or @ for a sum, and shows an error, or works it out. A line on a page often begins
    with a dash, so such text is given a space in front. Numbers are left as they are."""
    return [f" {v}" if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for v in row]
