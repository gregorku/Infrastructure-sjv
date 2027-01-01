"""Closed Engine operations used by the launcher. Not a Docker proxy."""

from __future__ import annotations

from decode_launcher.errors import DOCKER_UNAVAILABLE, LauncherError


class EngineClient:
    def cleanup_mode(self, mode):
        raise NotImplementedError

    def list_mode_containers(self, mode):
        raise NotImplementedError

    def inspect_image(self, image_id):
        raise NotImplementedError

    def create_decode_container(self, image_id, run_id, mode):
        raise NotImplementedError

    def inspect_container(self, container_id, mode):
        raise NotImplementedError

    def run_decode(self, container_id, jsonl, timeout_s, mode):
        raise NotImplementedError

    def kill_container(self, container_id, mode):
        raise NotImplementedError

    def remove_container(self, container_id, mode):
        raise NotImplementedError


class UnavailableEngine(EngineClient):
    def cleanup_mode(self, mode):
        del mode
        raise LauncherError(DOCKER_UNAVAILABLE)

    def list_mode_containers(self, mode):
        del mode
        raise LauncherError(DOCKER_UNAVAILABLE)

    def inspect_image(self, image_id):
        del image_id
        raise LauncherError(DOCKER_UNAVAILABLE)

    def create_decode_container(self, image_id, run_id, mode):
        del image_id, run_id, mode
        raise LauncherError(DOCKER_UNAVAILABLE)

    def inspect_container(self, container_id, mode):
        del container_id, mode
        raise LauncherError(DOCKER_UNAVAILABLE)

    def run_decode(self, container_id, jsonl, timeout_s, mode):
        del container_id, jsonl, timeout_s, mode
        raise LauncherError(DOCKER_UNAVAILABLE)

    def kill_container(self, container_id, mode):
        del container_id, mode
        raise LauncherError(DOCKER_UNAVAILABLE)

    def remove_container(self, container_id, mode):
        del container_id, mode
        raise LauncherError(DOCKER_UNAVAILABLE)
