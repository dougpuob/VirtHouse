"""Existing business endpoint tests exercise authenticated UI actions."""
from virthouse.api.access import require_admin
from virthouse.main import create_app as make_app


def create_app(*args, **kwargs):
    app = make_app(*args, **kwargs)
    app.dependency_overrides[require_admin] = lambda: None
    return app
