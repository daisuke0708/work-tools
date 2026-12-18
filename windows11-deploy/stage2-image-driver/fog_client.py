from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
import json


class FogApiError(RuntimeError):
    pass


def _list_from_payload(payload: Any, preferred_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
        for key in preferred_keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [x for x in value if isinstance(x, dict)]
        lists = [v for v in payload.values() if isinstance(v, list)]
        if len(lists) == 1:
            return [x for x in lists[0] if isinstance(x, dict)]
    return []


@dataclass
class FogClient:
    name: str
    base_url: str
    api_token: str
    user_token: str
    timeout: float = 5.0

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip('/')

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}/{path.lstrip('/')}"
        data = None if body is None else json.dumps(body).encode('utf-8')
        req = Request(url, data=data, method=method, headers={
            'Accept': 'application/json',
            'Content-Type': 'application/json',
            'fog-api-token': self.api_token,
            'fog-user-token': self.user_token,
        })
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode('utf-8', errors='replace')
        except HTTPError as exc:
            raw = exc.read().decode('utf-8', errors='replace')[:500]
            raise FogApiError(f"{self.name}: {method} {path} -> HTTP {exc.code}: {raw}") from exc
        except URLError as exc:
            raise FogApiError(f"{self.name}: API接続失敗: {exc.reason}") from exc
        if not raw.strip():
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FogApiError(f"{self.name}: JSON以外の応答: {raw[:300]}") from exc

    def system_info(self) -> Any:
        return self._request('GET', '/system/info')

    def get_hosts(self) -> list[dict[str, Any]]:
        return _list_from_payload(self._request('GET', '/host'), ('hosts', 'host'))

    def get_inventories(self) -> list[dict[str, Any]]:
        # FOG 1.5 does not support relation expansion. On servers exposing the
        # generic inventory class route, fetch inventory separately and join it
        # to Host by hostID. If the route is unavailable the caller falls back
        # to any inventory fields already present in the Host response.
        return _list_from_payload(self._request('GET', '/inventory'), ('inventories', 'inventory'))

    def get_active_tasks(self) -> list[dict[str, Any]]:
        return _list_from_payload(self._request('GET', '/task/active'), ('tasks', 'task'))

    def get_multicast_sessions(self) -> list[dict[str, Any]]:
        return _list_from_payload(self._request('GET', '/multicastsession/current'), ('multicastsessions', 'multicastSessions', 'sessions'))

    def search_images(self, term: str) -> list[dict[str, Any]]:
        return _list_from_payload(self._request('GET', f"/image/search/{quote(term, safe='')}"), ('images', 'image'))

    def assign_image(self, host_id: str, image_id: str) -> Any:
        return self._request('PUT', f'/host/{host_id}/edit', {'imageID': str(image_id)})

    def create_deploy_task(self, host_id: str) -> Any:
        return self._request('POST', f'/host/{host_id}/task', {'taskTypeID': '1'})
