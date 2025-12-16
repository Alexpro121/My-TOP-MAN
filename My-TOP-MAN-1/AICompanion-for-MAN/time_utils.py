import requests
from datetime import datetime
import pytz
from typing import Optional

def get_kyiv_time() -> Optional[datetime]:
    try:
        url = "http://worldtimeapi.org/api/timezone/Europe/Kyiv"
        response = requests.get(url, timeout=3)
        
        if response.status_code == 200:
            data = response.json()
            datetime_str = data['datetime']
            kyiv_time = datetime.fromisoformat(datetime_str)
            return kyiv_time
        else:
            return datetime.now(pytz.timezone('Europe/Kyiv'))
            
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError,
            ConnectionResetError, ConnectionAbortedError):
        return datetime.now(pytz.timezone('Europe/Kyiv'))
    except Exception:
        return datetime.now(pytz.timezone('Europe/Kyiv'))

def get_kyiv_time_str(format: str = "%H:%M") -> str:
    t = get_kyiv_time()
    if t:
        return t.strftime(format)
    return ""

def parse_time_string(time_str: str) -> tuple[int, int]:
    parts = time_str.strip().split(':')
    h = int(parts[0])
    m = int(parts[1]) if len(parts) > 1 else 0
    return h, m
