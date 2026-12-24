"""Locust load-test suite for Contextual Retrieval search, demo compare, and health endpoints.

Usage:
    locust -f research/benchmarks/locustfile.py --host http://127.0.0.1:8000
"""

from __future__ import annotations

from locust import HttpUser, between, task


class PublicDemoUser(HttpUser):
    wait_time = between(0.5, 2.0)

    @task(2)
    def health_ready(self) -> None:
        self.client.get("/health/ready")

    @task(2)
    def demo_overview(self) -> None:
        self.client.get("/api/v1/demo/overview")

    @task(5)
    def demo_compare(self) -> None:
        self.client.post(
            "/api/v1/demo/compare",
            json={
                "query": "What is the maximum bearing temperature limit in the SOP and which alarm triggers after 120 seconds?",
                "top_k": 4,
            },
        )
