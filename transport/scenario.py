"""Replay a labeled synthetic planning scenario through the regular clients."""

from io import BytesIO
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit

from .nlr import NlrClient
from .ors import OrsClient
from .schemas import positions


def synthetic_journey(path):
    try:
        scenario = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if scenario["synthetic"] is not True:
            raise ValueError
        start, end = positions(scenario["endpoints"], maximum=2)
        replies = scenario["replies"]
        if not isinstance(replies, dict) or not all(
                isinstance(value, list) and all(isinstance(entry, dict) and "response" in entry for entry in value)
                for value in replies.values()):
            raise ValueError
    except (OSError, ValueError, TypeError, KeyError):
        raise ValueError("Expected a labeled synthetic planning fixture") from None

    def opener(request, *, timeout):
        request_path = urlsplit(request.full_url).path
        coordinates = None
        if request_path.endswith("/nearby-route.json"):
            operation = "along_route"
        elif request_path.endswith("/driving-car/geojson"):
            body = json.loads(request.data)
            coordinates = body["coordinates"]
            operation = "route_legs" if body["instructions"] else "directions"
        elif request_path.endswith("/matrix/driving-car"):
            operation = "matrix"
            coordinates = json.loads(request.data)["locations"]
        else:
            operation = "unknown"
        match = next((entry["response"] for entry in replies.get(operation, ())
                      if entry.get("coordinates") == coordinates), None)
        if match is None:
            raise HTTPError(request.full_url, 404, "Synthetic fixture response missing", {}, BytesIO())
        return BytesIO(json.dumps(match).encode())

    return start, end, NlrClient("synthetic-fixture-token", opener=opener), OrsClient(
        "synthetic-fixture-token", opener=opener)
