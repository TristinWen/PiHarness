"""Compatibility imports for older local launch scripts."""
from piharness import services
from piharness.services import (
    API_URL, ROOT, SERVER_URL, active_configuration, active_model, check_listener,
    cleanup, ensure_proxy, healthy, selected_models, service_command, start_selected_server, stop_owned_server,
)


def __getattr__(name):
    return getattr(services, name)
