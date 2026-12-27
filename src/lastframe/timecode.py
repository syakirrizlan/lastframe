"""Times as text."""
import re


def clock(seconds):
    s = int(seconds or 0)
    return f"{s // 3600}:{s % 3600 // 60:02}:{s % 60:02}"


def parse_time(text):
    """'1:02:30' is h:m:s, '62:30' is m:s, and a plain number is minutes. None if it is not a time."""
    text = text.strip()
    if not re.fullmatch(r"\d+(:\d{1,2}){0,2}", text, re.ASCII):
        return None
    parts = [int(p) for p in text.split(":")]
    if len(parts) == 1:
        return parts[0] * 60
    if parts[-1] > 59 or (len(parts) == 3 and parts[1] > 59):
        return None
    seconds = 0
    for p in parts:
        seconds = seconds * 60 + p
    return seconds
