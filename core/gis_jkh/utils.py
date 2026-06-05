from typing import Any


def safe_get(data: Any, *keys: Any, default: Any = None) -> Any:
    try:
        for key in keys:
            if isinstance(data, (dict, list, tuple)):
                data = data[key]
            else:
                return default
        return data
    except (KeyError, IndexError, TypeError):
        return default
