from datetime import datetime


def current_time() -> str:
    """Return the current local weekday, date, time and UTC offset."""
    now = datetime.now().astimezone()
    return f"{now:%A}, {now.isoformat(timespec='seconds')}"
