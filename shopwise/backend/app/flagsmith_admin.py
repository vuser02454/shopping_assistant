"""Thin client for the Flagsmith Admin API.

Reused from the ShipSafe AI project, where every endpoint was verified against
the Flagsmith source (flagsmith/api) and a running instance. Authenticates
with an organisation (Master) API key, which must stay server-side.
"""

from __future__ import annotations

from typing import Any

import httpx


class FlagsmithError(RuntimeError):
    def __init__(self, method: str, path: str, status: int, body: str) -> None:
        super().__init__(f"Flagsmith {method} {path} -> HTTP {status}: {body[:400]}")
        self.status = status
        self.body = body


def _results(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict) and "results" in payload:
        return payload["results"]
    return payload


class FlagsmithAdminClient:
    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self._http = httpx.Client(
            base_url=f"{self.api_url}/api/v1",
            headers={"Authorization": f"Api-Key {api_key}"},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._http.close()

    # -- plumbing ---------------------------------------------------------
    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._http.request(method, path, **kwargs)
        if response.status_code >= 400:
            raise FlagsmithError(method, path, response.status_code, response.text)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def _get_all(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        params = dict(params or {})
        page = 1
        while True:
            payload = self._request("GET", path, params={**params, "page": page})
            if isinstance(payload, dict) and "results" in payload:
                items.extend(payload["results"])
                if not payload.get("next"):
                    return items
                page += 1
            else:
                return payload

    # -- discovery --------------------------------------------------------
    def health(self) -> dict[str, Any]:
        response = httpx.get(f"{self.api_url}/version/", timeout=10)
        response.raise_for_status()
        return response.json()

    def list_organisations(self) -> list[dict[str, Any]]:
        return self._get_all("/organisations/")

    def list_projects(self, organisation_id: int | None = None) -> list[dict[str, Any]]:
        params = {"organisation": organisation_id} if organisation_id else None
        return self._get_all("/projects/", params)

    def get_project(self, project_id: int) -> dict[str, Any]:
        return self._request("GET", f"/projects/{project_id}/")

    def list_environments(self, project_id: int) -> list[dict[str, Any]]:
        return self._get_all("/environments/", {"project": project_id})

    def create_project(self, organisation_id: int, name: str) -> dict[str, Any]:
        return self._request("POST", "/projects/", json={"name": name, "organisation": organisation_id})

    def create_environment(self, project_id: int, name: str) -> dict[str, Any]:
        return self._request("POST", "/environments/", json={"name": name, "project": project_id})

    # -- features ---------------------------------------------------------
    def list_features(self, project_id: int, environment_id: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if environment_id is not None:
            params["environment"] = environment_id
        return self._get_all(f"/projects/{project_id}/features/", params)

    def find_feature(self, project_id: int, name: str) -> dict[str, Any] | None:
        matches = self._get_all(f"/projects/{project_id}/features/", {"search": name})
        return next((f for f in matches if f["name"] == name), None)

    def get_feature(self, project_id: int, feature_id: int) -> dict[str, Any]:
        return self._request("GET", f"/projects/{project_id}/features/{feature_id}/")

    def create_multivariate_feature(
        self,
        project_id: int,
        *,
        name: str,
        description: str,
        control_value: str = "control",
        default_enabled: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/projects/{project_id}/features/",
            json={
                "name": name,
                "type": "MULTIVARIATE",
                "initial_value": control_value,
                "default_enabled": default_enabled,
                "description": description,
            },
        )

    def add_variation(
        self, project_id: int, feature_id: int, *, key: str, value: str
    ) -> dict[str, Any]:
        # `key` is only writable via this endpoint; "control" is reserved.
        return self._request(
            "POST",
            f"/projects/{project_id}/features/{feature_id}/mv-options/",
            json={
                "feature": feature_id,
                "type": "unicode",
                "string_value": value,
                "default_percentage_allocation": 0,
                "key": key,
            },
        )

    def list_variations(self, project_id: int, feature_id: int) -> list[dict[str, Any]]:
        return _results(self._request("GET", f"/projects/{project_id}/features/{feature_id}/mv-options/"))

    def get_feature_states(self, environment_key: str, feature_id: int) -> list[dict[str, Any]]:
        return _results(
            self._request(
                "GET",
                f"/environments/{environment_key}/featurestates/",
                params={"feature": feature_id},
            )
        )

    def set_feature_enabled(self, environment_key: str, feature_state_id: int, enabled: bool) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/environments/{environment_key}/featurestates/{feature_state_id}/",
            json={"enabled": enabled},
        )

    # -- warehouse --------------------------------------------------------
    def list_warehouse_connections(self, environment_key: str) -> list[dict[str, Any]]:
        return _results(self._request("GET", f"/environments/{environment_key}/warehouse-connections/"))

    def ensure_flagsmith_database_warehouse(self, environment_key: str) -> dict[str, Any]:
        connections = self.list_warehouse_connections(environment_key)
        if connections:
            return connections[0]
        return self._request(
            "POST",
            f"/environments/{environment_key}/warehouse-connections/",
            json={"warehouse_type": "postgres", "config": {"source": "flagsmith_database"}},
        )

    # -- metrics ----------------------------------------------------------
    def list_metrics(self, environment_key: str) -> list[dict[str, Any]]:
        return self._get_all(f"/environments/{environment_key}/experiment-metrics/")

    def create_metric(
        self,
        environment_key: str,
        *,
        name: str,
        event: str,
        aggregation: str = "occurrence",
        direction: str = "up",
        description: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/environments/{environment_key}/experiment-metrics/",
            json={
                "name": name,
                "description": description,
                "aggregation": aggregation,
                "direction": direction,
                "definition": {"version": 1, "event": event},
            },
        )

    # -- experiments ------------------------------------------------------
    def list_experiments(self, environment_key: str) -> list[dict[str, Any]]:
        return self._get_all(f"/environments/{environment_key}/experiments/")

    def get_experiment(self, environment_key: str, experiment_id: int) -> dict[str, Any]:
        return self._request("GET", f"/environments/{environment_key}/experiments/{experiment_id}/")

    def create_experiment(
        self,
        environment_key: str,
        *,
        feature_id: int,
        name: str,
        hypothesis: str,
        metrics: list[dict[str, Any]],
        variation_allocations: list[dict[str, Any]],
        rollout_percentage: float = 100,
        control_value: str = "control",
    ) -> dict[str, Any]:
        """`variation_allocations`: [{"multivariate_feature_option": id, "percentage_allocation": pct}].
        Control receives the remainder."""
        return self._request(
            "POST",
            f"/environments/{environment_key}/experiments/",
            json={
                "feature": feature_id,
                "name": name,
                "hypothesis": hypothesis,
                "metrics": metrics,
                "experiment_rollout": {
                    "enabled": True,
                    "rollout_percentage": rollout_percentage,
                    "feature_state_value": {"type": "string", "value": control_value},
                    "multivariate_feature_state_values": variation_allocations,
                },
            },
        )

    def update_rollout(
        self,
        environment_key: str,
        experiment_id: int,
        *,
        rollout_percentage: float,
        variation_allocations: list[dict[str, Any]],
        control_value: str = "control",
        enabled: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/environments/{environment_key}/experiments/{experiment_id}/rollout/",
            json={
                "enabled": enabled,
                "rollout_percentage": rollout_percentage,
                "feature_state_value": {"type": "string", "value": control_value},
                "multivariate_feature_state_values": variation_allocations,
            },
        )

    def start_experiment(self, environment_key: str, experiment_id: int) -> dict[str, Any]:
        return self._request("POST", f"/environments/{environment_key}/experiments/{experiment_id}/start/")

    def pause_experiment(self, environment_key: str, experiment_id: int) -> dict[str, Any]:
        return self._request("POST", f"/environments/{environment_key}/experiments/{experiment_id}/pause/")

    def complete_experiment(
        self,
        environment_key: str,
        experiment_id: int,
        *,
        decision: str,
        variant_id: int | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"rollout_decision": decision}
        if variant_id is not None:
            body["rollout_variant"] = variant_id
        return self._request(
            "POST", f"/environments/{environment_key}/experiments/{experiment_id}/complete/", json=body
        )

    def refresh_results(self, environment_key: str, experiment_id: int) -> None:
        self._request("POST", f"/environments/{environment_key}/experiments/{experiment_id}/results/refresh/")

    def get_results(self, environment_key: str, experiment_id: int) -> dict[str, Any] | None:
        return self._request("GET", f"/environments/{environment_key}/experiments/{experiment_id}/results/")[
            "results"
        ]

    def refresh_exposures(self, environment_key: str, experiment_id: int) -> None:
        self._request("POST", f"/environments/{environment_key}/experiments/{experiment_id}/exposures/refresh/")

    def get_exposures(self, environment_key: str, experiment_id: int) -> dict[str, Any] | None:
        return self._request("GET", f"/environments/{environment_key}/experiments/{experiment_id}/exposures/")[
            "exposures"
        ]
